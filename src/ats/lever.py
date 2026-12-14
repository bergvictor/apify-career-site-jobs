"""Lever Postings API: https://api.lever.co/v0/postings/{site}?mode=json (EU accounts: api.eu.lever.co)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from ..countries import country_code_from_name
from ..http_client import NotFoundError
from ..models import BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    make_salary,
    normalize_employment_type,
    normalize_workplace,
    parse_datetime,
    unique,
)
from .base import AtsAdapter, FetchContext, fetch_company_name

API_HOSTS = {None: "https://api.lever.co", "eu": "https://api.eu.lever.co"}
BOARD_HOSTS = {None: "https://jobs.lever.co", "eu": "https://jobs.eu.lever.co"}


def _description(posting: dict[str, Any]) -> str | None:
    parts: list[str] = []
    if posting.get("description"):
        parts.append(str(posting["description"]))
    for section in posting.get("lists") or []:
        if not isinstance(section, dict):
            continue
        heading = clean_str(section.get("text"))
        content = section.get("content") or ""
        if heading:
            parts.append(f"<h3>{heading}</h3>")
        if content:
            parts.append(content if "<ul" in content or "<ol" in content else f"<ul>{content}</ul>")
    if posting.get("additional"):
        parts.append(str(posting["additional"]))
    return "".join(parts) or None


def parse_postings(payload: Any, target: Target, *, include_description: bool) -> list[JobDraft]:
    if not isinstance(payload, list):
        raise ScrapeError("unexpected Lever response (expected a list of postings)")
    drafts: list[JobDraft] = []
    for posting in payload:
        if not isinstance(posting, dict) or not posting.get("id"):
            continue
        title = clean_str(posting.get("text"))
        if not title:
            continue
        categories = posting.get("categories") or {}
        primary = clean_str(categories.get("location"))
        locations = unique([clean_str(x) for x in categories.get("allLocations") or []] + [primary])
        salary_range = posting.get("salaryRange") or {}
        country = country_code_from_name(posting.get("country"))
        drafts.append(
            JobDraft(
                native_id=str(posting["id"]),
                title=title,
                department=clean_str(categories.get("department")),
                team=clean_str(categories.get("team")),
                location=primary or (locations[0] if locations else None),
                locations=locations,
                country_codes=[country] if country else [],
                workplace_type=normalize_workplace(posting.get("workplaceType")),
                employment_type=normalize_employment_type(categories.get("commitment")),
                posted_at=parse_datetime(posting.get("createdAt")),
                updated_at=parse_datetime(posting.get("updatedAt")),
                job_url=clean_str(posting.get("hostedUrl")),
                apply_url=clean_str(posting.get("applyUrl")),
                description_html=_description(posting) if include_description else None,
                salary=make_salary(
                    salary_range.get("min"), salary_range.get("max"), salary_range.get("currency"), salary_range.get("interval")
                )
                if isinstance(salary_range, dict)
                else None,
            )
        )
    return drafts


class LeverAdapter(AtsAdapter):
    name = "lever"

    def board_url(self, target: Target) -> str:
        return f"{BOARD_HOSTS.get(target.region, BOARD_HOSTS[None])}/{quote(target.slug, safe='')}"

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        # Without an explicit region try the global instance first, then the EU one: Lever answers an
        # account that lives in the other region with an empty list rather than a 404.
        regions: list[str | None] = [target.region] if target.region in ("eu",) else [None, "eu"]
        existed = False
        for region in regions:
            url = f"{API_HOSTS[region]}/v0/postings/{quote(target.slug, safe='')}"
            try:
                payload = await ctx.http.get_json(url, params={"mode": "json"})
            except NotFoundError:
                continue
            existed = True
            if isinstance(payload, list) and not payload and region is None and len(regions) > 1:
                continue
            drafts = parse_postings(payload, target, include_description=ctx.want_description)
            if drafts and not target.name:  # the API has no company name; the board page title has it
                name = await fetch_company_name(ctx, f"{BOARD_HOSTS[region]}/{quote(target.slug, safe='')}")
                for draft in drafts:
                    draft.company_name = name
            yield drafts
            return
        if not existed:
            raise BoardNotFoundError(f"Lever site '{target.slug}' not found (HTTP 404) - check the company name in the URL")
        yield []
