"""Personio public XML feed: https://{company}.jobs.personio.de/xml (also .jobs.personio.com)."""

from __future__ import annotations

import html
from collections.abc import AsyncIterator

from ..http_client import NotFoundError
from ..models import BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    normalize_employment_type,
    parse_datetime,
    seniority_from_hint,
    unique,
)
from .base import AtsAdapter, FetchContext, child_text, fetch_company_name, parse_xml


def _host(target: Target) -> str:
    tld = target.region if target.region in ("de", "com") else "de"
    return f"https://{target.slug}.jobs.personio.{tld}"


def parse_feed(content: bytes | str, target: Target, *, include_description: bool) -> list[JobDraft]:
    root = parse_xml(content, "Personio feed")
    if root.tag != "workzag-jobs":
        raise ScrapeError("unexpected Personio response (not a workzag-jobs XML feed)")
    host = _host(target)
    drafts: list[JobDraft] = []
    for position in root.iter("position"):
        native_id = child_text(position, "id")
        title = clean_str(child_text(position, "name"))
        if not native_id or not title:
            continue
        offices = unique(
            [clean_str(child_text(position, "office"))]
            + [clean_str(o.text) for o in position.findall("additionalOffices/office")]
        )
        description = None
        if include_description:
            parts: list[str] = []
            for section in position.findall("jobDescriptions/jobDescription"):
                heading = clean_str(child_text(section, "name"))
                value = child_text(section, "value")
                if heading:
                    parts.append(f"<h3>{html.escape(heading)}</h3>")
                if value:
                    parts.append(value)
            description = "".join(parts) or None
        url = f"{host}/job/{native_id}"
        drafts.append(
            JobDraft(
                native_id=native_id,
                title=title,
                company_name=clean_str(child_text(position, "subcompany")),
                department=clean_str(child_text(position, "department")),
                location=offices[0] if offices else None,
                locations=offices,
                employment_type=normalize_employment_type(child_text(position, "employmentType"), child_text(position, "schedule")),
                seniority_hint=seniority_from_hint(child_text(position, "seniority")),
                posted_at=parse_datetime(child_text(position, "createdAt")),
                job_url=url,
                apply_url=url,
                description_html=description,
            )
        )
    return drafts


class PersonioAdapter(AtsAdapter):
    name = "personio"

    def board_url(self, target: Target) -> str:
        return _host(target)

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        try:
            response = await ctx.http.get(f"{_host(target)}/xml", accept="application/xml, text/xml;q=0.9, */*;q=0.5")
        except NotFoundError as exc:
            raise BoardNotFoundError(f"Personio careers page '{target.slug}' not found (HTTP 404)") from exc
        drafts = parse_feed(response.content, target, include_description=ctx.want_description)
        if drafts and not target.name and any(not d.company_name for d in drafts):
            name = await fetch_company_name(ctx, f"{_host(target)}/")
            for draft in drafts:
                draft.company_name = draft.company_name or name
        yield drafts
