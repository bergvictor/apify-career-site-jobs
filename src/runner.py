"""Run orchestration, independent of the Apify Actor object so it can be tested with fakes."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from . import __version__
from .ats import ADAPTERS, FetchContext
from .charging import JOB_EVENT, JobSink
from .config import RunConfig
from .detect import detect_target, discover_boards, normalize_url, target_from_company
from .filters import JobFilter
from .http_client import HttpClient, HttpError
from .models import ATS_TITLES, Target
from .monitoring import KeyValueLike, SeenStore
from .normalize import to_iso
from .pipeline import CompanyResult, RunContext, process_target

STATE_KEY = "STATE"
MAX_URLS_FROM_LISTS = 10_000
_URL_IN_TEXT = re.compile(r"https?://[^\s\x22\x27<>]+")


@dataclass
class Unresolved:
    input: str
    reason: str

    def as_dict(self) -> dict[str, str]:
        return {"input": self.input, "reason": self.reason}


@dataclass
class RunOutcome:
    summary: dict[str, Any]
    status_message: str
    failed: bool


@dataclass
class ResolvedTargets:
    targets: list[Target] = field(default_factory=list)
    unresolved: list[Unresolved] = field(default_factory=list)
    duplicates: int = 0


class Runner:
    def __init__(
        self,
        cfg: RunConfig,
        *,
        http: HttpClient,
        sink: JobSink,
        log: logging.Logger,
        seen_kv: KeyValueLike | None = None,
        state_kv: KeyValueLike | None = None,
        now: datetime | None = None,
    ) -> None:
        self.cfg = cfg
        self.http = http
        self.sink = sink
        self.log = log
        self.seen_kv = seen_kv
        self.state_kv = state_kv
        self.now = now or datetime.now(UTC)
        self.results: dict[str, CompanyResult] = {}
        self._finished = False
        self._state_written = False

    # -- migration safety ---------------------------------------------------------------------------
    async def persist_state(self, *_: Any) -> None:
        """Save finished companies so a migrated/restarted run does not push (and charge) them twice."""
        if self._finished or self.state_kv is None:
            return
        done = {key: r.as_dict() for key, r in self.results.items() if r.status in ("ok", "not_found", "error")}
        if not done:
            return
        await self.state_kv.set_value(STATE_KEY, {"version": 1, "completed": done})
        self._state_written = True

    async def _load_state(self) -> dict[str, CompanyResult]:
        if self.state_kv is None:
            return {}
        value = await self.state_kv.get_value(STATE_KEY)
        restored: dict[str, CompanyResult] = {}
        if isinstance(value, dict) and isinstance(value.get("completed"), dict):
            for key, data in value["completed"].items():
                if not isinstance(data, dict):
                    continue
                restored[key] = CompanyResult(
                    ats=data.get("ats", ""),
                    slug=data.get("slug", ""),
                    company=data.get("company"),
                    board_url=data.get("boardUrl"),
                    source_url=data.get("sourceUrl"),
                    status=data.get("status", "ok"),
                    jobs_found=int(data.get("jobsFound") or 0),
                    jobs_matched=int(data.get("jobsMatched") or 0),
                    jobs_already_seen=int(data.get("jobsAlreadySeen") or 0),
                    jobs_pushed=int(data.get("jobsPushed") or 0),
                    detail_errors=int(data.get("detailErrors") or 0),
                    listing_complete=bool(data.get("listingComplete", True)),
                    error=data.get("error"),
                    duration_seconds=float(data.get("durationSeconds") or 0),
                )
        return restored

    # -- input resolution ---------------------------------------------------------------------------
    async def _expand_url_lists(self, unresolved: list[Unresolved]) -> list[str]:
        urls: list[str] = []
        for list_url in self.cfg.url_lists:
            try:
                response = await self.http.get(list_url, accept="text/plain, text/csv;q=0.9, */*;q=0.5", max_bytes=10 * 1024 * 1024)
            except HttpError as exc:
                unresolved.append(Unresolved(list_url, f"could not download the URL list: {exc}"))
                continue
            found = _URL_IN_TEXT.findall(response.text)
            if not found:
                unresolved.append(Unresolved(list_url, "the linked file contains no URLs"))
            urls.extend(u.rstrip(".,;)") for u in found)
        if len(urls) > MAX_URLS_FROM_LISTS:
            self.log.warning(f"Only the first {MAX_URLS_FROM_LISTS} URLs from linked URL lists are used.")
            urls = urls[:MAX_URLS_FROM_LISTS]
        return urls

    async def resolve_targets(self) -> ResolvedTargets:
        resolved = ResolvedTargets()
        candidates: list[Target] = []

        for entry in self.cfg.companies:
            target = target_from_company(entry)
            if target:
                candidates.append(target)
            elif isinstance(entry, dict) and str(entry.get("ats") or "").strip().lower() == "workday":
                resolved.unresolved.append(
                    Unresolved(
                        str(entry)[:200],
                        "invalid company entry - for Workday use the career-site URL as slug, e.g. "
                        "\"https://acme.wd5.myworkdayjobs.com/External\" (or \"acme.wd5/External\")",
                    )
                )
            else:
                resolved.unresolved.append(
                    Unresolved(
                        str(entry)[:200],
                        "invalid company entry - use {\"ats\": \"<" + "|".join(ADAPTERS) + ">\", \"slug\": \"<board name>\"}",
                    )
                )

        urls = list(self.cfg.start_urls) + await self._expand_url_lists(resolved.unresolved)
        websites: list[str] = []
        for raw in urls:
            url = normalize_url(raw)
            if not url:
                resolved.unresolved.append(Unresolved(raw[:300], "not a valid http(s) URL"))
                continue
            target = detect_target(url)
            if target:
                candidates.append(target)
            else:
                websites.append(url)

        if websites:
            semaphore = asyncio.Semaphore(self.cfg.max_concurrency)

            async def discover(url: str) -> tuple[str, Any]:
                async with semaphore:
                    return url, await discover_boards(url, self.http)

            for url, discovery in await asyncio.gather(*(discover(u) for u in websites)):
                if discovery.targets:
                    found = ", ".join(t.label for t in discovery.targets)
                    self.log.info(f"Found job board(s) {found} on {url}")
                    candidates.extend(discovery.targets)
                else:
                    resolved.unresolved.append(Unresolved(url, discovery.error or "no job board found"))

        seen: dict[str, Target] = {}
        for target in candidates:
            if target.key in seen:
                resolved.duplicates += 1
                continue
            seen[target.key] = target
        resolved.targets = list(seen.values())
        return resolved

    # -- main loop ----------------------------------------------------------------------------------
    async def run(self) -> RunOutcome:
        started_clock = time.monotonic()
        cfg = self.cfg
        resolved = await self.resolve_targets()
        for item in resolved.unresolved:
            self.log.warning(f"Skipped input {item.input}: {item.reason}")
        if resolved.duplicates:
            self.log.info(f"Ignored {resolved.duplicates} duplicate board(s) in the input.")

        if not resolved.targets:
            message = "No supported job board could be found in the input."
            if resolved.unresolved:
                message += " " + "; ".join(f"{u.input}: {u.reason}" for u in resolved.unresolved[:3])
            return RunOutcome(self._summary(resolved, started_clock), message[:900], failed=True)

        restored = await self._load_state()
        if restored:
            self.log.info(f"Resuming after a restart: {len(restored)} companies were already finished and are skipped.")
        self.results.update({k: v for k, v in restored.items() if k in {t.key for t in resolved.targets}})

        job_filter = JobFilter(
            title_keywords=cfg.title_keywords,
            exclude_title_keywords=cfg.exclude_title_keywords,
            locations=cfg.locations,
            remote_only=cfg.remote_only,
            posted_within_days=cfg.posted_within_days,
            now=self.now,
        )
        seen_store = SeenStore(self.seen_kv, cfg.monitoring_id, self.now.date()) if cfg.only_new_jobs and self.seen_kv else None
        ctx = RunContext(
            cfg=cfg,
            fetch=FetchContext(
                http=self.http, want_description=cfg.want_description, log=self.log, now=self.now,
                max_jobs=cfg.max_jobs_per_company,
            ),
            job_filter=job_filter,
            sink=self.sink,
            seen_store=seen_store,
            scraped_at=to_iso(self.now),
        )
        by_ats: dict[str, int] = {}
        for target in resolved.targets:
            by_ats[target.ats] = by_ats.get(target.ats, 0) + 1
        self.log.info(
            f"Collecting jobs from {len(resolved.targets)} companies ("
            + ", ".join(f"{n} {ATS_TITLES[a]}" for a, n in sorted(by_ats.items(), key=lambda kv: -kv[1]))
            + f"); descriptions: {cfg.description_format}; only new jobs: {'yes (' + cfg.monitoring_id + ')' if seen_store else 'no'}."
        )

        semaphore = asyncio.Semaphore(cfg.max_concurrency)
        pending = [t for t in resolved.targets if t.key not in self.results]

        async def worker(target: Target) -> None:
            async with semaphore:
                result = await process_target(ADAPTERS[target.ats], target, ctx)
            self.results[target.key] = result
            self._log_result(target, result)

        await asyncio.gather(*(worker(t) for t in pending))
        self._finished = True
        if self.state_kv is not None and (restored or self._state_written):
            await self.state_kv.set_value(STATE_KEY, None)  # finished: the resume record is no longer needed

        summary = self._summary(resolved, started_clock, ctx)
        ok = summary["companiesSucceeded"]
        failed_count = summary["companiesFailed"]
        message = f"Saved {summary['jobsPushed']} jobs from {ok} of {len(resolved.targets)} companies"
        if seen_store:
            message += f" ({summary['jobsAlreadySeen']} already seen in earlier runs)"
        if failed_count:
            message += f"; {failed_count} failed (see OUTPUT)"
        if self.sink.limit_reached:
            message += "; stopped early: the run's maximum charge limit was reached"
        failed = ok == 0 and not self.sink.limit_reached
        if failed:
            message = "No company could be scraped: " + "; ".join(
                f"{r.ats}/{r.slug}: {r.error}" for r in list(self.results.values())[:3]
            )
        return RunOutcome(summary, message[:900], failed)

    def _log_result(self, target: Target, result: CompanyResult) -> None:
        if result.status == "ok":
            if result.listing_complete:
                parts = [f"{result.jobs_found} jobs on board"]
            else:
                parts = [f"{result.jobs_found} jobs read (stopped paging early: enough jobs collected)"]
            if self.cfg.only_new_jobs or result.jobs_matched != result.jobs_found:
                parts.append(f"{result.jobs_matched} match filters")
            if self.cfg.only_new_jobs:
                parts.append(f"{result.jobs_already_seen} already seen")
            parts.append(f"{result.jobs_pushed} saved")
            self.log.info(f"{target.label}: " + ", ".join(parts) + f" ({result.duration_seconds:.1f}s)")
        elif result.status == "skipped":
            self.log.info(f"{target.label}: skipped ({result.error})")
        else:
            self.log.warning(f"{target.label}: {result.error}")

    def _summary(self, resolved: ResolvedTargets, started_clock: float, ctx: RunContext | None = None) -> dict[str, Any]:
        results = [self.results[t.key] for t in resolved.targets if t.key in self.results]
        finished = datetime.now(UTC)
        return {
            "actorVersion": __version__,
            "startedAt": to_iso(self.now),
            "finishedAt": to_iso(finished),
            "durationSeconds": round(time.monotonic() - started_clock, 2),
            "companiesRequested": len(resolved.targets),
            "companiesSucceeded": sum(1 for r in results if r.status == "ok"),
            "companiesFailed": sum(1 for r in results if r.status in ("error", "not_found")),
            "companiesSkipped": sum(1 for r in results if r.status == "skipped"),
            "jobsFound": sum(r.jobs_found for r in results),
            "jobsMatched": sum(r.jobs_matched for r in results),
            "jobsAlreadySeen": sum(r.jobs_already_seen for r in results),
            "jobsPushed": sum(r.jobs_pushed for r in results),
            "chargedEvent": JOB_EVENT,
            "chargeLimitReached": bool(self.sink.limit_reached),
            "contactsRedacted": {"emails": ctx.redaction.emails, "phones": ctx.redaction.phones} if ctx else {"emails": 0, "phones": 0},
            "settings": {
                "descriptionFormat": self.cfg.description_format,
                "onlyNewJobs": self.cfg.only_new_jobs,
                "monitoringId": self.cfg.monitoring_id if self.cfg.only_new_jobs else None,
                "titleKeywords": self.cfg.title_keywords,
                "excludeTitleKeywords": self.cfg.exclude_title_keywords,
                "locations": self.cfg.locations,
                "remoteOnly": self.cfg.remote_only,
                "postedWithinDays": self.cfg.posted_within_days,
                "maxJobsPerCompany": self.cfg.max_jobs_per_company,
                "redactContacts": self.cfg.redact_contacts,
            },
            "warnings": list(self.cfg.warnings),
            "unresolvedInputs": [u.as_dict() for u in resolved.unresolved],
            "duplicateInputsIgnored": resolved.duplicates,
            "http": {"requests": self.http.stats.requests, "retries": self.http.stats.retries, "failures": self.http.stats.failures},
            "companies": [r.as_dict() for r in results],
        }
