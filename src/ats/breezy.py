"""Breezy HR careers site feed: https://{company}.breezy.hr/json (``verbose=true`` adds the descriptions).

One request per company. Office street addresses in the feed are not copied.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from ..countries import country_code_from_name, guess_country
from ..http_client import NotFoundError
from ..models import BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    normalize_employment_type,
    normalize_workplace,
    parse_datetime,
    parse_salary_text,
    unique,
)
from .base import AtsAdapter, FetchContext

API_URL = "https://{company}.breezy.hr/json"


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _place(location: dict[str, Any]) -> tuple[str | None, str | None, list[str]]:
    """(display text, ISO country, place names) of one Breezy location."""
    country = _dict(location.get("country"))
    state = _dict(location.get("state"))
    names = unique([clean_str(location.get("city")), clean_str(state.get("name")), clean_str(country.get("name"))])
    text = clean_str(location.get("name")) or ", ".join(names) or None
    return text, country_code_from_name(country.get("id")) or country_code_from_name(country.get("name")), names


def _workplace(location: dict[str, Any]) -> str | None:
    if location.get("is_remote") is True:
        details = _dict(location.get("remote_details"))
        return normalize_workplace(details.get("value")) or "remote"  # 'fully' / 'hybrid'; 'temporary' = remote for now
    if location.get("is_remote") is False:
        return "onsite"
    return None


def parse_positions(payload: Any, target: Target, *, include_description: bool) -> list[JobDraft]:
    if not isinstance(payload, list):
        raise ScrapeError("unexpected Breezy HR response (expected a list of positions)")
    drafts: list[JobDraft] = []
    for position in payload:
        if not isinstance(position, dict) or not position.get("id"):
            continue
        title = clean_str(position.get("name"))
        if not title:
            continue
        primary = _dict(position.get("location"))
        places = [_place(primary)] if primary else []
        places += [_place(loc) for loc in position.get("locations") or [] if isinstance(loc, dict)]
        texts = unique(text for text, _, _ in places)
        countries = unique(code for _, code, _ in places)
        employment = _dict(position.get("type"))
        url = clean_str(position.get("url")) or f"https://{target.slug}.breezy.hr/p/{position.get('friendly_id') or position['id']}"
        drafts.append(
            JobDraft(
                native_id=str(position["id"]),
                title=title,
                company_name=clean_str(_dict(position.get("company")).get("name")),
                department=clean_str(position.get("department")),
                location=texts[0] if texts else None,
                locations=texts,
                country_codes=countries,
                location_hints=unique(name for _, _, names in places for name in names),
                workplace_type=_workplace(primary),
                employment_type=normalize_employment_type(employment.get("id"), employment.get("name")),
                posted_at=parse_datetime(position.get("published_date")),
                job_url=url,
                apply_url=f"{url.rstrip('/')}/apply",
                description_html=(position.get("description") or None) if include_description else None,
                salary=parse_salary_text(position.get("salary"), (countries or [guess_country(texts[0] if texts else None)])[0]),
            )
        )
    return drafts


class BreezyAdapter(AtsAdapter):
    name = "breezy"

    def board_url(self, target: Target) -> str:
        return f"https://{target.slug}.breezy.hr/"

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        params = {"verbose": "true"} if ctx.want_description else None
        try:
            payload = await ctx.http.get_json(API_URL.format(company=target.slug), params=params)
        except NotFoundError as exc:
            raise BoardNotFoundError(f"Breezy HR careers site '{target.slug}' not found (HTTP 404)") from exc
        yield parse_positions(payload, target, include_description=ctx.want_description)
