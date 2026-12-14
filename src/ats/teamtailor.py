"""Teamtailor career-site RSS feed: https://{company}.teamtailor.com/jobs.rss (or a custom career domain).

The feed returns 100 jobs by default; ``per_page`` and ``offset`` page through the rest.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator

from ..countries import country_code_from_name
from ..http_client import NotFoundError
from ..models import BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import clean_str, normalize_workplace, parse_datetime, unique
from .base import AtsAdapter, FetchContext, child_text, parse_xml

PAGE_SIZE = 100
MAX_PAGES = 100
_JOB_ID = re.compile(r"/jobs/(\d+)")


def base_url(target: Target) -> str:
    return f"https://{target.slug}" if "." in target.slug else f"https://{target.slug}.teamtailor.com"


def parse_feed(content: bytes | str, target: Target, *, include_description: bool) -> list[JobDraft]:
    root = parse_xml(content, "Teamtailor feed")
    channel = root.find("channel")
    if root.tag != "rss" or channel is None:
        raise ScrapeError("unexpected Teamtailor response (not an RSS feed)")
    company = clean_str(child_text(channel, "title"))
    drafts: list[JobDraft] = []
    for item in channel.findall("item"):
        title = clean_str(child_text(item, "title"))
        link = clean_str(child_text(item, "link"))
        guid = clean_str(child_text(item, "guid"))
        match = _JOB_ID.search(link or "")
        native_id = match.group(1) if match else guid
        if not title or not native_id:
            continue
        places: list[str] = []
        countries: list[str | None] = []
        hints: list[str | None] = []
        for location in item.findall("locations/location"):
            city = clean_str(child_text(location, "city"))
            country = clean_str(child_text(location, "country"))
            name = clean_str(child_text(location, "name"))
            places.append(", ".join(unique([city, country])) or name)
            countries.append(country_code_from_name(country))
            hints.extend([name, city, country])
        places = unique(places)
        drafts.append(
            JobDraft(
                native_id=native_id,
                title=title,
                company_name=company,
                department=clean_str(child_text(item, "department")),
                team=clean_str(child_text(item, "role")),
                location=places[0] if places else None,
                locations=places,
                country_codes=unique(countries),
                location_hints=unique(hints),
                workplace_type=normalize_workplace(child_text(item, "remoteStatus")),
                posted_at=parse_datetime(child_text(item, "pubDate")),
                job_url=link,
                apply_url=f"{link.rstrip('/')}/applications/new" if link else None,
                description_html=child_text(item, "description") if include_description else None,
            )
        )
    return drafts


class TeamtailorAdapter(AtsAdapter):
    name = "teamtailor"
    paginated = True

    def board_url(self, target: Target) -> str:
        return f"{base_url(target)}/jobs"

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        url = f"{base_url(target)}/jobs.rss"
        seen: set[str] = set()
        for page in range(MAX_PAGES):
            try:
                response = await ctx.http.get(
                    url,
                    params={"per_page": PAGE_SIZE, "offset": page * PAGE_SIZE},
                    accept="application/rss+xml, application/xml;q=0.9, text/xml;q=0.9, */*;q=0.5",
                )
            except NotFoundError as exc:
                if page == 0:
                    raise BoardNotFoundError(f"Teamtailor career site '{base_url(target)}' not found (HTTP 404)") from exc
                return
            drafts = parse_feed(response.content, target, include_description=ctx.want_description)
            fresh = [d for d in drafts if d.native_id not in seen]
            seen.update(d.native_id for d in fresh)
            yield fresh
            if len(drafts) < PAGE_SIZE or not fresh:
                return
