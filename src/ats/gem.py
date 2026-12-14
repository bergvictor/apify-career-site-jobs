"""Gem job board API: https://api.gem.com/job_board/v0/{board}/job_posts/ (boards at jobs.gem.com/{board}).

One request per company; descriptions are included.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from ..http_client import NotFoundError
from ..models import BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    normalize_employment_type,
    normalize_workplace,
    parse_datetime,
    unique,
)
from .base import AtsAdapter, FetchContext, fetch_company_name

API_URL = "https://api.gem.com/job_board/v0/{board}/job_posts/"
BOARD_URL = "https://jobs.gem.com/{board}"


def _name(value: Any) -> str | None:
    return clean_str(value.get("name")) if isinstance(value, dict) else None


def parse_job_posts(payload: Any, target: Target, *, include_description: bool) -> list[JobDraft]:
    if not isinstance(payload, list):
        raise ScrapeError("unexpected Gem response (expected a list of job posts)")
    drafts: list[JobDraft] = []
    for post in payload:
        if not isinstance(post, dict) or post.get("id") in (None, ""):
            continue
        title = clean_str(post.get("title"))
        if not title:
            continue
        primary = _name(post.get("location"))
        offices = [o for o in post.get("offices") or [] if isinstance(o, dict)]
        office_places = unique([_name(o.get("location")) for o in offices] + [clean_str(o.get("name")) for o in offices])
        departments = unique(_name(d) for d in post.get("departments") or [])
        url = clean_str(post.get("absolute_url")) or f"{BOARD_URL.format(board=quote(target.slug, safe=''))}/{post['id']}"
        drafts.append(
            JobDraft(
                native_id=str(post["id"]),
                title=title,
                department=departments[0] if departments else None,
                location=primary,
                locations=unique([primary, *(_name(o.get("location")) for o in offices)]),
                location_hints=office_places,
                workplace_type=normalize_workplace(post.get("location_type")),
                employment_type=normalize_employment_type(post.get("employment_type")),
                posted_at=parse_datetime(post.get("first_published_at") or post.get("created_at")),
                updated_at=parse_datetime(post.get("updated_at")),
                job_url=url,
                apply_url=url,
                description_html=(post.get("content") or None) if include_description else None,
            )
        )
    return drafts


class GemAdapter(AtsAdapter):
    name = "gem"

    def board_url(self, target: Target) -> str:
        return BOARD_URL.format(board=quote(target.slug, safe=""))

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        try:
            payload = await ctx.http.get_json(API_URL.format(board=quote(target.slug, safe="")))
        except NotFoundError as exc:
            raise BoardNotFoundError(f"Gem job board '{target.slug}' not found (HTTP 404) - use the name from jobs.gem.com/<name>") from exc
        drafts = parse_job_posts(payload, target, include_description=ctx.want_description)
        if drafts and not target.name:  # the API has no company name; the board page title has it
            name = await fetch_company_name(ctx, self.board_url(target))
            for draft in drafts:
                draft.company_name = name
        yield drafts
