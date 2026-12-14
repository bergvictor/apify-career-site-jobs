"""Jobylon job widget: https://cdn.jobylon.com/jobs/companies/{company_id}/embed/v1/ plus each job's page on emp.jobylon.com.

Jobylon is a Swedish ATS used across the Nordics and the Netherlands. Its customers put this widget on their own careers
pages; it needs nothing but the public company id and returns every published job (title, place, job link) in one
response, which the widget then pages through in the browser. The posting date, the address and the full ad are in the
job page's schema.org JobPosting data, read with one request per kept job (skipped with descriptionFormat "none" unless
a date filter needs the date). Contact persons on the job page are never read.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any

from ..countries import country_code_from_name, fold, guess_country
from ..http_client import NotFoundError
from ..models import (
    PENDING_DATE,
    PENDING_LOCATION,
    PENDING_WORKPLACE,
    BoardNotFoundError,
    JobDraft,
    ScrapeError,
    Target,
)
from ..normalize import (
    clean_str,
    normalize_employment_type,
    normalize_workplace,
    parse_datetime,
    seniority_from_hint,
    unique,
)
from .base import AtsAdapter, FetchContext, find_json_ld

WIDGET_URL = "https://cdn.jobylon.com/jobs/companies/{company}/embed/v1/"
# The widget pages in the browser; the response always holds every published job.
WIDGET_PARAMS = {"target": "jobylon-jobs-widget", "page_size": "100"}
COMPANY_URL = "https://emp.jobylon.com/companies/{company}/"
PAGE_MAX_BYTES = 4 * 1024 * 1024

_BACKSLASH = chr(92)
# var html_embed = '<div class="jobylon-job-list">...'; (a JavaScript string literal)
_HTML_EMBED = re.compile(r"var\s+html_embed\s*=\s*'((?:[^'" + _BACKSLASH * 2 + r"]|" + _BACKSLASH * 2 + r".)*)'", re.DOTALL)
_JS_ESCAPE = re.compile(_BACKSLASH * 2 + r"(u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|.)", re.DOTALL)
_JS_SIMPLE_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}
_JOB_START = re.compile(r"<div\s+id=[\x22\x27]jobylon-job-(\d+)[\x22\x27]", re.IGNORECASE)
_JOB_TITLE = re.compile(r"<div\s+class=[\x22\x27]jobylon-job-title\b[^\x22\x27]*[\x22\x27][^>]*>(.*?)</div>", re.IGNORECASE | re.DOTALL)
_DETAIL = re.compile(r"<li\s+class=[\x22\x27]jobylon-([a-z-]+)[\x22\x27][^>]*>(?:\s*<strong>.*?</strong>)?(.*?)</li>", re.IGNORECASE | re.DOTALL)
_READ_MORE = re.compile(r"<a\s+class=[\x22\x27]jobylon-apply-btn[\x22\x27]\s+href=[\x22\x27]([^\x22\x27]+)[\x22\x27]", re.IGNORECASE)
_APPLY = re.compile(r"<a\s+class=[\x22\x27][^\x22\x27]*\bjobylon-actual-apply-btn\b[^\x22\x27]*[\x22\x27]\s+href=[\x22\x27]([^\x22\x27]+)[\x22\x27]", re.IGNORECASE)
_OG_TITLE = re.compile(r"<meta\s[^>]*property=[\x22\x27]og:title[\x22\x27][^>]*content=[\x22\x27]([^\x22\x27]{1,200})[\x22\x27]", re.IGNORECASE)
_PAGE_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_WORKSPACE = re.compile(r"<li\s+class=[\x22\x27]job-detail-workspace[\x22\x27][^>]*>(.*?)</li>", re.IGNORECASE | re.DOTALL)
_TAGS = re.compile(r"<[^>]+>")

# Jobylon's experience levels and workplace types as its pages show them (Swedish, Norwegian, Danish, Finnish, Dutch,
# German and English labels, accents folded).
_ENTRY_LEVEL = re.compile(r"\b(ingangsniva|inngangsniva|indgangsniveau|lahtotaso|instapniveau|einstieg\w*|entry)\b")
_WORKSPACE_WORDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("hybrid", re.compile(r"\bhybrid\w*")),
    ("remote", re.compile(r"\b(distans\w*|remote|etatyo\w*|fjernarbe\w*|op afstand|thuiswerk\w*|fernarbeit|mobiles arbeiten)\b")),
    ("onsite", re.compile(r"\b(pa plats|pa stedet|pa kontoret|on ?site|in office|paikan paalla|lahityo\w*|op locatie|op kantoor|vor ort)\b")),
)


def js_unescape(value: str) -> str:
    """Decode the escapes of a JavaScript string literal (Jobylon writes \\u003C for '<' and so on)."""

    def replace(match: re.Match[str]) -> str:
        escape = match.group(1)
        if escape[0] in "ux" and len(escape) > 1:
            return chr(int(escape[1:], 16))
        return _JS_SIMPLE_ESCAPES.get(escape, escape)

    return _JS_ESCAPE.sub(replace, value)


def _text(fragment: str | None) -> str | None:
    return clean_str(_TAGS.sub(" ", fragment)) if fragment else None


def seniority_hint(experience: str | None) -> str | None:
    """Jobylon's experience level ('Ingångsnivå', 'Lähtötaso', 'Entry level', 'Senior') as a seniority hint."""
    if not experience:
        return None
    if _ENTRY_LEVEL.search(fold(experience)):
        return "junior"
    return seniority_from_hint(experience)


def workplace_from_label(label: str | None) -> str | None:
    """'Arbete på plats' -> 'onsite', 'Distansarbete' -> 'remote', 'Hybridarbete' -> 'hybrid'."""
    if not label:
        return None
    explicit = normalize_workplace(label)
    if explicit:
        return explicit
    folded = fold(label)
    for value, pattern in _WORKSPACE_WORDS:
        if pattern.search(folded):
            return value
    return None


def parse_widget(script: str, target: Target) -> list[JobDraft]:
    match = _HTML_EMBED.search(script or "")
    if not match:
        raise ScrapeError("unexpected Jobylon widget response (no job list)")
    markup = js_unescape(match.group(1))
    starts = list(_JOB_START.finditer(markup))
    drafts: list[JobDraft] = []
    seen: set[str] = set()
    for index, start in enumerate(starts):
        native_id = start.group(1)
        block = markup[start.start() : starts[index + 1].start() if index + 1 < len(starts) else len(markup)]
        title_match = _JOB_TITLE.search(block)
        title = _text(title_match.group(1)) if title_match else None
        link = _READ_MORE.search(block)
        if not title or not link or native_id in seen:
            continue
        seen.add(native_id)
        details: dict[str, str] = {}
        for name, value in _DETAIL.findall(block):
            text = _text(value)
            if text and name.lower() not in details:
                details[name.lower()] = text
        place = details.get("location")
        pending = {PENDING_DATE, PENDING_WORKPLACE}  # the date and the workplace type are on the job page
        if not (place and guess_country(place)):
            pending.add(PENDING_LOCATION)
        apply = _APPLY.search(block)
        drafts.append(
            JobDraft(
                native_id=native_id,
                title=title,
                location=place,
                locations=[place] if place else [],
                employment_type=normalize_employment_type(details.get("employment-type")),
                seniority_hint=seniority_hint(details.get("experience")),
                job_url=clean_str(link.group(1)),
                apply_url=clean_str(apply.group(1)) if apply else None,
                detail_ref=clean_str(link.group(1)),
                pending=pending,
            )
        )
    return drafts


def company_name_from_page(page_html: str) -> str | None:
    """The company name from its Jobylon company page (og:title 'LKAB'; <title> 'LKAB | Jobylon')."""
    match = _OG_TITLE.search(page_html or "")
    if match and clean_str(match.group(1)):
        return clean_str(match.group(1))
    title = _PAGE_TITLE.search(page_html or "")
    if title:
        name = clean_str(re.sub(r"\s*\|\s*Jobylon\s*$", "", title.group(1), flags=re.IGNORECASE))
        if name and name.lower() != "jobylon":
            return name
    return None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _place(address: dict[str, Any]) -> tuple[str | None, str | None, list[str]]:
    """(display text, ISO country, place names) from a schema.org PostalAddress.

    Jobylon fills addressLocality and a free-text streetAddress that usually ends with the country
    ('Malmskillnadsgatan 32, Stockholm, Sverige'); addressCountry is used when present.
    """
    locality = clean_str(address.get("addressLocality"))
    street = clean_str(address.get("streetAddress"))
    country_text = clean_str(address.get("addressCountry")) if isinstance(address.get("addressCountry"), str) else None
    if not country_text and street:
        last = clean_str(street.split(",")[-1])
        if last and country_code_from_name(last) and len(last) > 2:
            country_text = last
    code = country_code_from_name(country_text)
    text = ", ".join(unique([locality, country_text])) or None
    return text, code, unique([locality, country_text])


def apply_job_page(draft: JobDraft, page_html: str, *, include_description: bool) -> None:
    """Copy the date, places, workplace type and ad from the job page (no contact data is read)."""
    posting = find_json_ld(page_html, "JobPosting")
    if posting is None:
        raise ScrapeError("no JobPosting data on the Jobylon job page")
    draft.posted_at = parse_datetime(posting.get("datePosted")) or draft.posted_at
    places = posting.get("jobLocation") if isinstance(posting.get("jobLocation"), list) else [posting.get("jobLocation")]
    texts: list[str | None] = []
    for place in places:
        text, code, names = _place(_dict(_dict(place).get("address")))
        texts.append(text)
        draft.country_codes = unique([*draft.country_codes, code])
        draft.location_hints = unique([*draft.location_hints, *names])
    texts = unique(texts)
    if texts:
        draft.location, draft.locations = texts[0], texts
    workspace = _WORKSPACE.search(page_html)
    draft.workplace_type = workplace_from_label(_text(workspace.group(1)) if workspace else None) or draft.workplace_type
    employment = posting.get("employmentType")
    employment = " ".join(employment) if isinstance(employment, list) else employment
    draft.employment_type = normalize_employment_type(employment) or draft.employment_type
    organization = _dict(posting.get("hiringOrganization"))
    draft.company_name = draft.company_name or clean_str(organization.get("name"))
    if include_description:
        draft.description_html = posting.get("description") or draft.description_html
    draft.pending.clear()


class JobylonAdapter(AtsAdapter):
    name = "jobylon"
    needs_detail = True
    # Job pages are full HTML pages (~150 KB each): fetch at most two at a time to stay polite.
    detail_concurrency = 2

    def board_url(self, target: Target) -> str:
        return COMPANY_URL.format(company=target.slug)

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        try:
            response = await ctx.http.get(
                WIDGET_URL.format(company=target.slug),
                params=WIDGET_PARAMS,
                accept="application/javascript, text/javascript, */*;q=0.5",
            )
        except NotFoundError as exc:
            raise BoardNotFoundError(
                f"Jobylon company '{target.slug}' not found (HTTP 404) - use the number from emp.jobylon.com/companies/<number>-<name>"
            ) from exc
        drafts = parse_widget(response.text, target)
        if drafts and not target.name:
            name = await self._company_name(target, ctx)
            for draft in drafts:
                draft.company_name = name
        yield drafts

    async def _company_name(self, target: Target, ctx: FetchContext) -> str | None:
        try:
            response = await ctx.http.get(
                self.board_url(target), accept="text/html,*/*;q=0.5", max_bytes=64 * 1024, truncate=True
            )
        except Exception:  # noqa: BLE001 - the name is a nice-to-have; the job pages also carry it
            return None
        return company_name_from_page(response.text)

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
