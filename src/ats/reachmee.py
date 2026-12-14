"""ReachMee (Talentech) career site: https://web103.reachmee.com/ext/{installation}/{customer}/main?site={site}&validator={key}.

ReachMee runs the careers sites of Swedish universities, government agencies and other employers. The page that customers
embed on their own careers pages lists every published job in a server-rendered table; each customer chooses its
columns (title, place, organization, employment form, reference number, application deadline), but the column ids
are the same everywhere. The ad is on the job page, one request per kept job (skipped with descriptionFormat "none").

Every URL needs the site's public key ("validator"): it comes from the input URL or from the customer's embed script
(/customerjs/{installation}-{customer}-{site}.js). These pages show no publication date, so postedAt stays empty.
The job page's contact persons are never read. ReachMee's RSS host (site106.reachmee.com) disallows all robots in its
robots.txt, so it is not used.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from ..countries import guess_country
from ..http_client import NotFoundError
from ..models import PENDING_LOCATION, BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import clean_str, normalize_employment_type, unique
from .base import AtsAdapter, FetchContext, div_inner_html

DEFAULT_HOST = "web103.reachmee.com"
PAGE_MAX_BYTES = 2 * 1024 * 1024
_SLUG = re.compile(r"^(I\d{3})-(\d{1,7})-(\d{1,4})$", re.IGNORECASE)
_VALIDATOR = re.compile(r"^[0-9a-f]{16,64}$", re.IGNORECASE)
_LANG = re.compile(r"^[A-Za-z]{2}$")
_JS_VALIDATOR = re.compile(r"\bvar\s+validator\s*=\s*[\x22\x27]([0-9a-fA-F]{16,64})[\x22\x27]")
_JS_LANG = re.compile(r"\bvar\s+langDef\s*=\s*[\x22\x27]([A-Za-z]{2})[\x22\x27]")
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_THEAD = re.compile(r"<thead\b.*?</thead>", re.IGNORECASE | re.DOTALL)
_TBODY = re.compile(r"<tbody\b[^>]*>(.*?)</tbody>", re.IGNORECASE | re.DOTALL)
_HEADER = re.compile(r"<th\b[^>]*\bid=[\x22\x27]col-(\d+)[\x22\x27]", re.IGNORECASE)
_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
_CELL = re.compile(r"<td\b[^>]*>(.*?)</td>", re.IGNORECASE | re.DOTALL)
_JOB_LINK = re.compile(
    r"<a\s[^>]*?href=[\x22\x27](?P<href>[^\x22\x27]*/job\?[^\x22\x27]*?\bjob_id=(?P<id>\d+)[^\x22\x27]*)[\x22\x27][^>]*>(?P<title>.*?)</a\s*>",
    re.IGNORECASE | re.DOTALL,
)
# Helper spans inside table cells: the mobile label ("Sista ansökningsdag:") and the hidden sort key.
_CELL_NOISE = re.compile(r"<span\b[^>]*(?:show-mobile|display:\s*none)[^>]*>.*?</span>", re.IGNORECASE | re.DOTALL)
_TAGS = re.compile(r"<[^>]+>")
_PLACE_LINE = re.compile(r"<p\b[^>]*\bclass=[\x22\x27][^\x22\x27]*\bextid\b[^\x22\x27]*[\x22\x27][^>]*>(.*?)</p>", re.IGNORECASE | re.DOTALL)
_HEADING = re.compile(r"<h1\b[^>]*\bid=[\x22\x27]jobad-heading[\x22\x27]", re.IGNORECASE)
_AD_BODY = re.compile(r"<div\b[^>]*\bclass=[\x22\x27]jobad-body\b[^\x22\x27]*[\x22\x27][^>]*>", re.IGNORECASE)

# Column ids of the job table (the same for every customer, whatever the header text says).
COLUMN_PLACE = "9"  # Ort / Location
COLUMN_ORGANIZATION = "11"  # Fakultet, Affärsområde, Organisation
COLUMN_EMPLOYMENT = "17"  # Anställningsform / Type of employment


def split_slug(slug: str) -> tuple[str, str, str]:
    match = _SLUG.match(slug or "")
    if not match:
        raise ScrapeError(f"invalid ReachMee site id '{slug}' (expected installation-customer-site, e.g. I011-853-6)")
    return match.group(1).upper(), match.group(2), match.group(3)


def site_key_from_url(target: Target) -> tuple[str | None, str | None]:
    """(validator, lang) from the input URL when it is a page of this ReachMee site."""
    if not target.source_url:
        return None, None
    parts = urlsplit(target.source_url)
    try:
        installation, customer, site = split_slug(target.slug)
    except ScrapeError:
        return None, None
    segments = [s for s in parts.path.split("/") if s]
    if len(segments) < 3 or segments[0].lower() != "ext" or segments[1].upper() != installation or segments[2] != customer:
        return None, None
    query = parse_qs(parts.query)
    if (query.get("site") or [""])[0] != site:
        return None, None
    validator = (query.get("validator") or [""])[0]
    lang = (query.get("lang") or [""])[0]
    return (validator if _VALIDATOR.match(validator) else None), (lang.upper() if _LANG.match(lang) else None)


def parse_customer_js(script: str) -> tuple[str | None, str | None]:
    """(validator, default language) from a customer's embed script."""
    validator = _JS_VALIDATOR.search(script or "")
    lang = _JS_LANG.search(script or "")
    return (validator.group(1).lower() if validator else None), (lang.group(1).upper() if lang else None)


def _cell_text(cell: str) -> str | None:
    return clean_str(_TAGS.sub(" ", _CELL_NOISE.sub(" ", cell)))


def company_from_title(page_html: str) -> str | None:
    """'Linköpings universitet | Lediga jobb' -> 'Linköpings universitet'."""
    match = _TITLE.search(page_html or "")
    if not match:
        return None
    name = clean_str(match.group(1).split("|")[0])
    return name or None


def parse_job_list(page_html: str, target: Target, page_url: str) -> list[JobDraft]:
    page_html = page_html or ""
    tbody = _TBODY.search(page_html)
    if tbody is None:
        if "mainjoblist" in page_html or "joblist-heading" in page_html:
            return []  # a site without open jobs ("Det finns inga lediga tjänster att söka")
        raise ScrapeError("unexpected ReachMee careers page (no job list)")
    thead = _THEAD.search(page_html)
    columns = _HEADER.findall(thead.group(0)) if thead else []
    company = company_from_title(page_html)
    drafts: list[JobDraft] = []
    seen: set[str] = set()
    for row in _ROW.findall(tbody.group(1)):
        link = _JOB_LINK.search(row)
        if not link:
            continue
        native_id = link.group("id")
        title = clean_str(_TAGS.sub(" ", link.group("title")))
        if not title or native_id in seen:
            continue
        seen.add(native_id)
        cells = _CELL.findall(row)
        values = {column: _cell_text(cell) for column, cell in zip(columns, cells, strict=False)}
        place = values.get(COLUMN_PLACE)
        job_url = urljoin(page_url, clean_str(link.group("href")) or "")
        pending = set() if place and guess_country(place) else {PENDING_LOCATION}
        drafts.append(
            JobDraft(
                native_id=native_id,
                title=title,
                company_name=company,
                department=values.get(COLUMN_ORGANIZATION),
                location=place,
                locations=[place] if place else [],
                employment_type=normalize_employment_type(values.get(COLUMN_EMPLOYMENT)),
                job_url=job_url,
                apply_url=job_url.replace("/job?", "/apply?", 1),
                detail_ref=job_url,
                pending=pending,
            )
        )
    return drafts


def apply_job_page(draft: JobDraft, page_html: str, *, include_description: bool) -> None:
    """Copy the place and the ad from a ReachMee job page (its contact section is never read)."""
    if not _HEADING.search(page_html or ""):
        raise ScrapeError("the ReachMee job page is empty (the job may have been unpublished)")
    for line in _PLACE_LINE.findall(page_html):
        if "<span" in line.lower():
            continue  # labelled lines such as "Referensnummer HR 2026/32"
        place = clean_str(_TAGS.sub(" ", line))
        if place:
            if not draft.location:
                draft.location, draft.locations = place, [place]
            draft.location_hints = unique([*draft.location_hints, place])
        break
    if include_description:
        draft.description_html = div_inner_html(page_html, _AD_BODY) or draft.description_html
    draft.pending.clear()


class ReachMeeAdapter(AtsAdapter):
    name = "reachmee"
    needs_detail = True

    def __init__(self) -> None:
        # target key -> (validator, lang), learned while reading a site (board_url then links to the working page).
        self._site_keys: dict[str, tuple[str, str | None]] = {}

    def _list_url(self, target: Target, validator: str | None, lang: str | None) -> str:
        installation, customer, site = split_slug(target.slug)
        params = {"site": site}
        if validator:
            params["validator"] = validator
        if lang:
            params["lang"] = lang
        return f"https://{target.region or DEFAULT_HOST}/ext/{installation}/{customer}/main?{urlencode(params)}"

    def board_url(self, target: Target) -> str:
        """The job-list page; it only opens with the site's key, known from the input URL or once the site was read."""
        validator, lang = self._site_keys.get(target.key) or site_key_from_url(target)
        try:
            return self._list_url(target, validator, lang)
        except ScrapeError:
            return f"https://{target.region or DEFAULT_HOST}/"

    async def _site_key(self, target: Target, ctx: FetchContext) -> tuple[str, str | None]:
        validator, lang = site_key_from_url(target)
        if validator:
            return validator, lang
        installation, customer, site = split_slug(target.slug)
        script_url = f"https://{target.region or DEFAULT_HOST}/customerjs/{installation}-{customer}-{site}.js"
        not_found = BoardNotFoundError(
            f"ReachMee career site '{target.slug}' not found - paste the company's careers page or the ReachMee job-list URL"
        )
        try:
            response = await ctx.http.get(script_url, accept="application/javascript, text/javascript, */*;q=0.5")
        except NotFoundError as exc:
            raise not_found from exc
        validator, default_lang = parse_customer_js(response.text)
        if not validator:
            raise not_found  # unknown sites get an empty script
        return validator, lang or default_lang

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        validator, lang = await self._site_key(target, ctx)
        self._site_keys[target.key] = (validator, lang)
        url = self._list_url(target, validator, lang)
        try:
            response = await ctx.http.get(url, accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.5")
        except NotFoundError as exc:
            raise BoardNotFoundError(f"ReachMee career site '{target.slug}' not found (HTTP 404)") from exc
        yield parse_job_list(response.text, target, response.url)

    async def enrich(self, draft: JobDraft, target: Target, ctx: FetchContext) -> None:
        if not draft.detail_ref:
            return
        try:
            response = await ctx.http.get(
                str(draft.detail_ref),
                accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
                max_bytes=PAGE_MAX_BYTES,
                truncate=True,
            )
        except NotFoundError:
            return
        apply_job_page(draft, response.text, include_description=ctx.want_description)
