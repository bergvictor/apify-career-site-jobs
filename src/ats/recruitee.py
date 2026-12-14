"""Recruitee careers-site API: https://{company}.recruitee.com/api/offers/."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from ..countries import country_code_from_name
from ..http_client import NotFoundError
from ..models import BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    make_salary,
    normalize_employment_type,
    parse_datetime,
    seniority_from_hint,
    unique,
)
from .base import AtsAdapter, FetchContext


def _place(location: dict[str, Any]) -> str | None:
    parts = unique(clean_str(location.get(k)) for k in ("city", "state", "country"))
    return ", ".join(parts) or clean_str(location.get("name"))


def parse_offers(payload: Any, target: Target, *, include_description: bool) -> list[JobDraft]:
    offers = payload.get("offers") if isinstance(payload, dict) else None
    if not isinstance(offers, list):
        raise ScrapeError("unexpected Recruitee response (no 'offers' list)")
    drafts: list[JobDraft] = []
    for offer in offers:
        if not isinstance(offer, dict) or offer.get("id") is None:
            continue
        if offer.get("status") not in (None, "published"):
            continue
        title = clean_str(offer.get("title"))
        if not title:
            continue
        locations = [loc for loc in offer.get("locations") or [] if isinstance(loc, dict)]
        places = unique(_place(loc) for loc in locations)
        primary = clean_str(offer.get("location")) or (places[0] if places else None)
        countries = unique(
            [country_code_from_name(loc.get("country_code")) for loc in locations] + [country_code_from_name(offer.get("country_code"))]
        )
        if offer.get("hybrid") is True:
            workplace = "hybrid"
        elif offer.get("remote") is True:
            workplace = "remote"
        elif offer.get("on_site") is True:
            workplace = "onsite"
        else:
            workplace = None
        description = None
        if include_description:
            body = offer.get("description") or ""
            requirements = offer.get("requirements") or ""
            description = body + (f"<h3>Requirements</h3>{requirements}" if requirements.strip() else "") or None
        salary = offer.get("salary") if isinstance(offer.get("salary"), dict) else {}
        drafts.append(
            JobDraft(
                native_id=str(offer["id"]),
                title=title,
                company_name=clean_str(offer.get("company_name")),
                department=clean_str(offer.get("department")),
                location=primary,
                locations=places or ([primary] if primary else []),
                country_codes=countries,
                location_hints=unique([clean_str(offer.get("city")), clean_str(offer.get("state_name")), clean_str(offer.get("country"))]),
                workplace_type=workplace,
                employment_type=normalize_employment_type(offer.get("employment_type_code")),
                seniority_hint=seniority_from_hint(offer.get("experience_code")),
                posted_at=parse_datetime(offer.get("published_at") or offer.get("created_at")),
                updated_at=parse_datetime(offer.get("updated_at")),
                job_url=clean_str(offer.get("careers_url")),
                apply_url=clean_str(offer.get("careers_apply_url")) or clean_str(offer.get("careers_url")),
                description_html=description,
                salary=make_salary(salary.get("min"), salary.get("max"), salary.get("currency"), salary.get("period")),
            )
        )
    return drafts


class RecruiteeAdapter(AtsAdapter):
    name = "recruitee"

    def board_url(self, target: Target) -> str:
        return f"https://{target.slug}.recruitee.com"

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        try:
            payload = await ctx.http.get_json(f"https://{target.slug}.recruitee.com/api/offers/")
        except NotFoundError as exc:
            raise BoardNotFoundError(f"Recruitee careers site '{target.slug}' not found (HTTP 404)") from exc
        yield parse_offers(payload, target, include_description=ctx.want_description)
