"""Job filters applied before descriptions are fetched and before anything is charged."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

from .countries import country_name, fold, resolve_location_term
from .models import PENDING_DATE, PENDING_LOCATION, PENDING_WORKPLACE, JobDraft
from .normalize import days_ago

_WORKPLACE_WORDS = ("remote", "hybrid", "onsite")


def _matcher(term: str) -> re.Pattern[str] | str:
    """Short terms (AI, QA, IT, UK) match whole words only; longer ones match anywhere."""
    folded = fold(term)
    if len(folded) <= 3:
        return re.compile(rf"(?<!\w){re.escape(folded)}(?!\w)")
    return folded


def _hit(matcher: re.Pattern[str] | str, haystack: str) -> bool:
    return bool(matcher.search(haystack)) if isinstance(matcher, re.Pattern) else matcher in haystack


@dataclass
class JobFilter:
    title_keywords: list[str] = field(default_factory=list)
    exclude_title_keywords: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    remote_only: bool = False
    posted_within_days: int | None = None
    now: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        self._include = [_matcher(k) for k in self.title_keywords if fold(k)]
        self._exclude = [_matcher(k) for k in self.exclude_title_keywords if fold(k)]
        self._locations = [(_matcher(t), resolve_location_term(t)) for t in self.locations if fold(t)]
        # Location terms such as "Remote" also match a job's workplace type.
        self._workplace_terms = any(_hit(m, word) for m, _ in self._locations for word in _WORKPLACE_WORDS)

    @property
    def active(self) -> bool:
        return bool(self._include or self._exclude or self._locations or self.remote_only or self.posted_within_days)

    def matches(self, job: JobDraft) -> bool:
        return self.check(job) is True

    def check(self, job: JobDraft) -> bool | None:
        """True / False, or None when the outcome depends on facts the listing does not show (``job.pending``).

        Such jobs are kept provisionally and checked again once their detail request has filled the facts in.
        """
        title = fold(job.title)
        if self._include and not any(_hit(m, title) for m in self._include):
            return False
        if any(_hit(m, title) for m in self._exclude):
            return False
        undecided = False
        if self.remote_only and job.workplace_type != "remote":
            if job.workplace_type is None and PENDING_WORKPLACE in job.pending:
                undecided = True
            else:
                return False
        if self.posted_within_days is not None:
            age = days_ago(job.posted_at or job.updated_at, self.now)
            if age is None or age > self.posted_within_days:
                if age is None and job.min_age_days is not None and job.min_age_days > self.posted_within_days:
                    return False  # e.g. Workday "Posted 30+ Days Ago" is older than any window up to 30 days
                if PENDING_DATE in job.pending:
                    undecided = True
                else:
                    return False
        if self._locations and not self._location_hit(job):
            if PENDING_LOCATION in job.pending or (PENDING_WORKPLACE in job.pending and self._workplace_terms):
                undecided = True
            else:
                return False
        return None if undecided else True

    def _location_hit(self, job: JobDraft) -> bool:
        places = [job.location, *job.locations, *job.location_hints, job.workplace_type]
        places += [country_name(code) for code in job.countries]
        haystack = fold(" | ".join(p for p in places if p))
        return any(_hit(m, haystack) or (code is not None and code in job.countries) for m, code in self._locations)
