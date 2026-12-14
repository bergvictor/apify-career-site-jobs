"""Remember which jobs were already delivered, so scheduled runs with ``onlyNewJobs`` output only new ones.

State lives in a named key-value store (kept across runs), one record per monitoring id and company:
``{"seen": {jobId: firstSeenDate}, "missing": {jobId: missingSinceDate}}``. A record is written only when it
changes. Jobs that disappear from the board are forgotten after ``FORGET_AFTER_DAYS`` of absence, which
also protects against a board briefly returning an incomplete list.
"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

from .models import Target

STATE_STORE_NAME = "career-site-jobs-monitoring"
FORGET_AFTER_DAYS = 14
MAX_IDS_PER_COMPANY = 100_000


class KeyValueLike(Protocol):
    async def get_value(self, key: str, default_value: Any = None) -> Any: ...

    async def set_value(self, key: str, value: Any, content_type: str | None = None) -> None: ...


def record_key(monitoring_id: str, target: Target) -> str:
    slug = target.slug.lower()
    safe = re.sub(r"[^a-z0-9._-]+", "-", slug).strip("-")[:100] or "board"
    if safe != slug:
        safe = f"{safe}-{hashlib.sha1(slug.encode('utf-8')).hexdigest()[:8]}"
    return f"seen--{monitoring_id}--{target.ats}--{safe}"


class SeenStore:
    def __init__(self, kv: KeyValueLike, monitoring_id: str, today: date | None = None) -> None:
        self._kv = kv
        self._monitoring_id = monitoring_id
        self._today = today or datetime.now(UTC).date()
        self._records: dict[str, dict[str, Any]] = {}

    async def load(self, target: Target) -> set[str]:
        """Job ids delivered for this company in earlier runs."""
        key = record_key(self._monitoring_id, target)
        value = await self._kv.get_value(key)
        record: dict[str, Any] = {"seen": {}, "missing": {}}
        if isinstance(value, dict):
            record["seen"] = {str(k): str(v) for k, v in (value.get("seen") or {}).items()}
            record["missing"] = {str(k): str(v) for k, v in (value.get("missing") or {}).items()}
        self._records[key] = record
        return set(record["seen"])

    async def save(self, target: Target, delivered_ids: list[str], listing_ids: set[str] | None) -> int:
        """Add delivered ids; with a complete listing also age out jobs no longer on the board.

        Returns the number of ids now stored. Nothing is written when nothing changed.
        """
        key = record_key(self._monitoring_id, target)
        record = self._records.get(key)
        if record is None:
            await self.load(target)
            record = self._records[key]
        seen: dict[str, str] = record["seen"]
        missing: dict[str, str] = record["missing"]
        today = self._today.isoformat()
        changed = False
        for job_id in delivered_ids:
            if job_id not in seen:
                seen[job_id] = today
                changed = True
        if listing_ids is not None:
            cutoff = (self._today - timedelta(days=FORGET_AFTER_DAYS)).isoformat()
            for job_id in list(seen):
                if job_id in listing_ids:
                    if missing.pop(job_id, None) is not None:
                        changed = True
                elif job_id not in missing:
                    missing[job_id] = today
                    changed = True
                elif missing[job_id] < cutoff:
                    del seen[job_id]
                    del missing[job_id]
                    changed = True
        if len(seen) > MAX_IDS_PER_COMPANY:  # keep the newest ids
            for job_id in sorted(seen, key=seen.__getitem__)[: len(seen) - MAX_IDS_PER_COMPANY]:
                seen.pop(job_id, None)
                missing.pop(job_id, None)
            changed = True
        if changed:
            await self._kv.set_value(
                key,
                {
                    "version": 1,
                    "monitoringId": self._monitoring_id,
                    "ats": target.ats,
                    "slug": target.slug,
                    "updatedAt": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                    "seen": seen,
                    "missing": missing,
                },
            )
        return len(seen)
