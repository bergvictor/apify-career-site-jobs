"""Pay-per-event charging: one ``job`` event per job pushed to the default dataset.

Uses the Apify SDK's own mechanism (``Actor.push_data(..., charged_event_name=...)``), which pushes only
as many items as the user's "max cost per run" allows and charges exactly those. When the limit is
reached the run stops collecting more jobs and finishes cleanly.
"""

from __future__ import annotations

import asyncio
from typing import Any, Protocol

JOB_EVENT = "job"
PUSH_BATCH_SIZE = 250
_UNLIMITED_PROBE = 1_000_000_000


class JobSink(Protocol):
    limit_reached: bool
    pushed: int

    def remaining(self) -> int | None:
        """How many more jobs can be charged, or None when unlimited."""

    async def push(self, items: list[dict[str, Any]]) -> int:
        """Push and charge items; returns how many were actually pushed."""


class ApifyJobSink:
    """Pushes job records through the Apify SDK with the ``job`` event, respecting the charge limit."""

    def __init__(self, actor: Any, event_name: str = JOB_EVENT) -> None:
        self._actor = actor
        self._event = event_name
        self._lock = asyncio.Lock()
        self.limit_reached = False
        self.pushed = 0

    def _limit_for(self, count: int) -> int:
        manager = self._actor.get_charging_manager()
        return manager.compute_push_data_limit(items_count=count, event_name=self._event, is_default_dataset=True)

    def remaining(self) -> int | None:
        if self.limit_reached:
            return 0
        allowed = self._limit_for(_UNLIMITED_PROBE)
        return None if allowed >= _UNLIMITED_PROBE else allowed

    async def push(self, items: list[dict[str, Any]]) -> int:
        pushed_now = 0
        async with self._lock:  # one writer at a time keeps the limit check and the charge consistent
            for start in range(0, len(items), PUSH_BATCH_SIZE):
                if self.limit_reached:
                    break
                batch = items[start : start + PUSH_BATCH_SIZE]
                allowed = self._limit_for(len(batch))
                if allowed < len(batch):
                    self.limit_reached = True
                    batch = batch[:allowed]
                if batch:
                    result = await self._actor.push_data(batch, charged_event_name=self._event)
                    if getattr(result, "event_charge_limit_reached", False):
                        self.limit_reached = True
                    pushed_now += len(batch)
        self.pushed += pushed_now
        return pushed_now
