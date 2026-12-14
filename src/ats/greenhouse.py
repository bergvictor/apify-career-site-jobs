"""Greenhouse Job Board API: https://boards-api.greenhouse.io/v1/boards/{token}/jobs (also serves EU boards)."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from ..http_client import NotFoundError
from ..models import BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import (
    clean_str,
    make_salary,
    normalize_employment_type,
    normalize_interval,
    normalize_workplace,
    parse_datetime,
    unescape_html_payload,
    unique,
)
from .base import AtsAdapter, FetchContext

API_URL = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
_LOCATION_SPLIT = re.compile(r"\s*(?:[;|]|\N{BULLET}|\N{MIDDLE DOT})\s*")


def _metadata(job: dict[str, Any]) -> dict[str, str]:
    """Custom fields as {lower-cased name: text value}."""
    out: dict[str, str] = {}
    for field in job.get("metadata") or []:
        if not isinstance(field, dict):
            continue
        name = clean_str(field.get("name"))
        value = field.get("value")
        if isinstance(value, list):
            value = ", ".join(str(v) for v in value if v)
        value = clean_str(value)
        if name and value:
            out[name.lower()] = value
    return out


def _salary(ranges: Any) -> dict[str, Any] | None:
    if not isinstance(ranges, list):
        return None
    usable = [r for r in ranges if isinstance(r, dict) and (r.get("min_cents") or r.get("max_cents"))]
    if not usable:
        return None
    currency = usable[0].get("currency_type")
    same = [r for r in usable if r.get("currency_type") == currency]
    mins = [r["min_cents"] / 100 for r in same if isinstance(r.get("min_cents"), (int, float))]
    maxs = [r["max_cents"] / 100 for r in same if isinstance(r.get("max_cents"), (int, float))]
    interval = normalize_interval(usable[0].get("title"))
    return make_salary(min(mins) if mins else None, max(maxs) if maxs else None, currency, interval)


def parse_jobs(payload: Any, target: Target, *, include_description: bool) -> list[JobDraft]:
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        raise ScrapeError("unexpected Greenhouse response (no 'jobs' list)")
    drafts: list[JobDraft] = []
    for job in jobs:
        if not isinstance(job, dict) or job.get("id") is None:
            continue
        title = clean_str(job.get("title"))
        if not title:
            continue
        location_name = clean_str((job.get("location") or {}).get("name"))
        locations = unique(clean_str(part) for part in _LOCATION_SPLIT.split(location_name or ""))
        offices = [o for o in job.get("offices") or [] if isinstance(o, dict)]
        office_places = unique([clean_str(o.get("location")) for o in offices] + [clean_str(o.get("name")) for o in offices])
        departments = unique(clean_str(d.get("name")) for d in job.get("departments") or [] if isinstance(d, dict))
        meta = _metadata(job)
        employment = normalize_employment_type(
            *(value for key, value in meta.items() if any(k in key for k in ("employment", "job type", "time type", "commitment", "contract")))
        )
        workplace = normalize_workplace(
            next((value for key, value in meta.items() if any(k in key for k in ("workplace", "remote", "location type", "work type", "work model"))), None)
        )
        url = clean_str(job.get("absolute_url"))
        drafts.append(
            JobDraft(
                native_id=str(job["id"]),
                title=title,
                company_name=clean_str(job.get("company_name")),
                department=departments[0] if departments else None,
                location=location_name or (office_places[0] if office_places else None),
                locations=locations or office_places[:1],
                location_hints=office_places,
                workplace_type=workplace,
                employment_type=employment,
                posted_at=parse_datetime(job.get("first_published")),
                updated_at=parse_datetime(job.get("updated_at")),
                job_url=url,
                apply_url=url,
                description_html=unescape_html_payload(job.get("content")) if include_description else None,
                salary=_salary(job.get("pay_input_ranges")),
            )
        )
    return drafts


class GreenhouseAdapter(AtsAdapter):
    name = "greenhouse"

    def board_url(self, target: Target) -> str:
        return f"https://job-boards.greenhouse.io/{quote(target.slug, safe='')}"

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        params = {"pay_transparency": "true"}
        if ctx.want_description:
            params["content"] = "true"
        try:
            payload = await ctx.http.get_json(API_URL.format(token=quote(target.slug, safe="")), params=params)
        except NotFoundError as exc:
            raise BoardNotFoundError(f"Greenhouse board '{target.slug}' not found (HTTP 404) - check the board token") from exc
        yield parse_jobs(payload, target, include_description=ctx.want_description)
