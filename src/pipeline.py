"""Per-company processing: fetch -> derive -> filter -> new-only -> cap -> enrich -> format -> push -> remember."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field, replace
from typing import Any

from .ats import AtsAdapter, FetchContext
from .charging import JobSink
from .config import RunConfig
from .countries import guess_country
from .filters import JobFilter
from .http_client import HttpError
from .models import BoardNotFoundError, JobDraft, ScrapeError, Target
from .monitoring import SeenStore
from .normalize import classify_seniority, html_to_text, infer_workplace, sanitize_html, unique
from .redact import RedactionStats, redact_text

CHUNK_SIZE = 100  # jobs enriched + pushed + remembered at a time


@dataclass
class CompanyResult:
    ats: str
    slug: str
    company: str | None = None
    board_url: str | None = None
    source_url: str | None = None
    status: str = "pending"  # ok | error | not_found | skipped
    jobs_found: int = 0
    jobs_matched: int = 0
    jobs_already_seen: int = 0
    jobs_pushed: int = 0
    detail_errors: int = 0
    listing_complete: bool = True
    error: str | None = None
    duration_seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "ats": self.ats,
            "slug": self.slug,
            "company": self.company,
            "boardUrl": self.board_url,
            "sourceUrl": self.source_url,
            "status": self.status,
            "jobsFound": self.jobs_found,
            "jobsMatched": self.jobs_matched,
            "jobsAlreadySeen": self.jobs_already_seen,
            "jobsPushed": self.jobs_pushed,
            "detailErrors": self.detail_errors,
            "listingComplete": self.listing_complete,
            "error": self.error,
            "durationSeconds": round(self.duration_seconds, 2),
        }


@dataclass
class RunContext:
    cfg: RunConfig
    fetch: FetchContext
    job_filter: JobFilter
    sink: JobSink
    seen_store: SeenStore | None
    scraped_at: str
    redaction: RedactionStats = field(default_factory=RedactionStats)
    run_job_ids: set[str] = field(default_factory=set)


def prepare_draft(draft: JobDraft) -> JobDraft:
    """Derive locations, ISO countries and a workplace fallback so filters and output agree."""
    draft.locations = unique(draft.locations) or ([draft.location] if draft.location else [])
    if not draft.location and draft.locations:
        draft.location = draft.locations[0]
    codes = list(draft.country_codes)
    for place in [draft.location, *draft.locations, *draft.location_hints]:
        code = guess_country(place)
        if code:
            codes.append(code)
    draft.countries = unique(code for code in codes if code)
    if not draft.workplace_type:
        draft.workplace_type = infer_workplace([draft.location, *draft.locations], draft.title)
    return draft


def build_record(draft: JobDraft, target: Target, ctx: RunContext, source_url: str) -> dict[str, Any]:
    cfg = ctx.cfg
    record: dict[str, Any] = {
        "id": f"{target.ats}:{target.slug.lower()}:{draft.native_id}",
        "atsJobId": draft.native_id,
        "ats": target.ats,
        "company": target.name or draft.company_name or target.slug,
        "companySlug": target.slug,
        "title": draft.title,
        "department": draft.department,
        "team": draft.team,
        "location": draft.location,
        "locations": draft.locations,
        "country": draft.countries[0] if draft.countries else None,
        "countries": draft.countries,
        "workplaceType": draft.workplace_type,
        "isRemote": draft.workplace_type == "remote",
        "employmentType": draft.employment_type,
        "seniority": classify_seniority(draft.title, draft.seniority_hint),
        "postedAt": draft.posted_at,
        "updatedAt": draft.updated_at,
        "jobUrl": draft.job_url,
        "applyUrl": draft.apply_url or draft.job_url,
        "salary": draft.salary,
        "description": None,
    }
    if cfg.description_format != "none" and draft.description_html:
        redactor = (lambda text: redact_text(text, ctx.redaction)) if cfg.redact_contacts else None
        if cfg.description_format in ("text", "both"):
            text = html_to_text(draft.description_html)
            record["description"] = redactor(text) if (redactor and text) else text
        if cfg.description_format in ("html", "both"):
            safe_html = sanitize_html(draft.description_html, text_filter=redactor, drop_contact_links=cfg.redact_contacts)
            if cfg.description_format == "html":
                record["description"] = safe_html
            else:
                record["descriptionHtml"] = safe_html
    elif cfg.description_format == "both":
        record["descriptionHtml"] = None
    record["sourceUrl"] = source_url
    record["scrapedAt"] = ctx.scraped_at
    return record


async def _enrich_all(adapter: AtsAdapter, drafts: list[JobDraft], target: Target, fetch: FetchContext) -> int:
    if adapter.detail_concurrency > 0 or adapter.detail_delay_s > 0:
        gate = asyncio.Semaphore(adapter.detail_concurrency if adapter.detail_concurrency > 0 else max(1, len(drafts)))

        async def paced(draft: JobDraft) -> None:
            async with gate:
                if adapter.detail_delay_s > 0:
                    await asyncio.sleep(adapter.detail_delay_s)
                await adapter.enrich(draft, target, fetch)

        results = await asyncio.gather(*(paced(d) for d in drafts), return_exceptions=True)
    else:
        results = await asyncio.gather(*(adapter.enrich(d, target, fetch) for d in drafts), return_exceptions=True)
    errors = [r for r in results if isinstance(r, BaseException)]
    for error in errors:
        if isinstance(error, asyncio.CancelledError):
            raise error
    return len(errors)


async def process_target(adapter: AtsAdapter, target: Target, ctx: RunContext) -> CompanyResult:
    """Collect one company's jobs. Never raises for scraping problems: they end up in the result."""
    cfg = ctx.cfg
    result = CompanyResult(
        ats=target.ats,
        slug=target.slug,
        company=target.name,
        board_url=adapter.board_url(target),
        source_url=target.source_url,
    )
    started = time.monotonic()
    log = ctx.fetch.log
    fetch = replace(ctx.fetch, listing_complete=True)  # per-company copy (adapters may flag an incomplete listing)
    try:
        if ctx.sink.limit_reached:
            result.status = "skipped"
            result.error = "charge limit reached before this company was processed"
            return result
        seen = await ctx.seen_store.load(target) if ctx.seen_store else None
        kept: list[JobDraft] = []
        decided = 0  # kept jobs whose filter outcome did not depend on a detail request
        listing_ids: set[str] = set()
        complete_listing = True
        cap = cfg.max_jobs_per_company
        async for page in adapter.iter_pages(target, fetch):
            for draft in page:
                result.jobs_found += 1
                listing_ids.add(draft.native_id)
                prepare_draft(draft)
                if not result.company and draft.company_name:
                    result.company = draft.company_name
                verdict = ctx.job_filter.check(draft)
                if verdict is False:
                    continue
                draft.recheck = verdict is None  # depends on facts only the detail request provides
                result.jobs_matched += 1
                job_key = f"{target.key}:{draft.native_id}"
                if job_key in ctx.run_job_ids:
                    continue
                if seen is not None and draft.native_id in seen:
                    result.jobs_already_seen += 1
                    continue
                ctx.run_job_ids.add(job_key)
                kept.append(draft)
                decided += not draft.recheck
            if adapter.paginated and cap and decided >= cap:
                complete_listing = False  # listings are newest-first; no need to read further
                break
            if ctx.sink.limit_reached:
                complete_listing = False
                break
        if not fetch.listing_complete:
            complete_listing = False
        # Some boards only reveal their full public URL while being read (ReachMee's site key).
        result.board_url = adapter.board_url(target)

        kept.sort(key=lambda d: d.posted_at or d.updated_at or "", reverse=True)

        # Enrich, push (charge) and remember in chunks: a timeout or the charge limit never loses work already
        # done, and detail requests are only made for jobs the user's budget can still pay for. Detail requests
        # also complete facts the listing lacked; jobs that fail the filters afterwards are dropped (not charged).
        source_url = target.source_url or result.board_url or ""
        detail_for_all = cfg.want_description and adapter.needs_detail
        delivered: list[str] = []
        dropped_after_detail = 0
        index = 0
        while index < len(kept):
            want = CHUNK_SIZE
            if cap:
                want = min(want, cap - result.jobs_pushed)
            remaining = ctx.sink.remaining()
            if remaining is not None:
                want = min(want, remaining)
            if want <= 0:
                break
            chunk = kept[index : index + want]
            index += len(chunk)
            to_enrich = chunk if detail_for_all else [draft for draft in chunk if draft.recheck]
            if to_enrich:
                result.detail_errors += await _enrich_all(adapter, to_enrich, target, fetch)
                enriched = {id(draft) for draft in to_enrich}
                accepted: list[JobDraft] = []
                for draft in chunk:
                    if id(draft) in enriched and ctx.job_filter.check(prepare_draft(draft)) is not True:
                        result.jobs_matched -= 1
                        dropped_after_detail += 1
                        continue
                    accepted.append(draft)
                chunk = accepted
            if not chunk:
                continue
            records = [build_record(draft, target, ctx, source_url) for draft in chunk]
            pushed = await ctx.sink.push(records)
            result.jobs_pushed += pushed
            delivered.extend(draft.native_id for draft in chunk[:pushed])
            if not result.company and records:
                result.company = records[0]["company"]
            last_chunk = index >= len(kept) or bool(cap and result.jobs_pushed >= cap)
            if ctx.seen_store is not None and pushed and not last_chunk:
                await ctx.seen_store.save(target, delivered, None)
            if pushed < len(chunk) or ctx.sink.limit_reached:
                break
        if result.detail_errors:
            log.warning(
                f"{target.label}: {result.detail_errors} job detail request(s) failed; those jobs are kept without "
                "description, or skipped when a filter needed the missing details"
            )
        if dropped_after_detail:
            log.debug(f"{target.label}: {dropped_after_detail} job(s) did not match the filters once their details were loaded")
        if ctx.seen_store is not None:
            await ctx.seen_store.save(target, delivered, listing_ids if complete_listing else None)
        result.status = "ok"
        result.listing_complete = complete_listing
    except BoardNotFoundError as exc:
        result.status = "not_found"
        result.error = str(exc)
    except ScrapeError as exc:
        result.status = "error"
        result.error = str(exc)
    except HttpError as exc:
        result.status = "error"
        result.error = f"{exc} ({exc.url})"
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - one bad company must never fail the run
        result.status = "error"
        result.error = f"{type(exc).__name__}: {exc}"
    finally:
        result.duration_seconds = time.monotonic() - started
    return result
