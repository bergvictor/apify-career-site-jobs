"""Core data structures shared by the ATS adapters and the pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Order matters only for display (README, input schema enum).
SUPPORTED_ATS: tuple[str, ...] = (
    "greenhouse",
    "lever",
    "ashby",
    "workday",
    "smartrecruiters",
    "recruitee",
    "workable",
    "personio",
    "teamtailor",
    "easycruit",
    "jobylon",
    "reachmee",
    "varbi",
    "bamboohr",
    "breezy",
    "pinpoint",
    "rippling",
    "jazzhr",
    "gem",
)

ATS_TITLES: dict[str, str] = {
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "ashby": "Ashby",
    "workday": "Workday",
    "smartrecruiters": "SmartRecruiters",
    "recruitee": "Recruitee",
    "workable": "Workable",
    "personio": "Personio",
    "teamtailor": "Teamtailor",
    "easycruit": "EasyCruit",
    "jobylon": "Jobylon",
    "reachmee": "ReachMee",
    "varbi": "Varbi",
    "bamboohr": "BambooHR",
    "breezy": "Breezy HR",
    "pinpoint": "Pinpoint",
    "rippling": "Rippling",
    "jazzhr": "JazzHR",
    "gem": "Gem",
}

# Filter-relevant facts that some listings show only partly; the job's detail request completes them.
PENDING_LOCATION = "location"  # e.g. Workday "3 Locations", or a place without a recognizable country
PENDING_DATE = "date"  # the listing has no (exact) posting date
PENDING_WORKPLACE = "workplace"  # remote / hybrid / on-site is only in the detail


@dataclass(frozen=True)
class Target:
    """One company job board to collect.

    ``slug`` is the board identifier in the ATS (Greenhouse board token, Lever site name,
    SmartRecruiters company id, Recruitee/Workable/Personio/EasyCruit/BambooHR/Breezy/JazzHR/Varbi
    subdomain, Rippling and Gem board name, Jobylon numeric company id). For Teamtailor and Pinpoint it
    is either the ``<company>`` subdomain or a full career-site host such as ``jobs.example.com``. For
    Workday it is ``<tenant>/<site>`` and ``region`` holds the career-site host. For ReachMee it is
    ``<installation>-<customer>-<site>`` (e.g. ``I011-853-6``) and ``region`` holds the career-site host.
    """

    ats: str
    slug: str
    # Lever: "eu" | None. Personio: "de" | "com". Workday and ReachMee: host, e.g. "acme.wd5.myworkdayjobs.com".
    region: str | None = None
    source_url: str | None = None  # The input URL this board was found from.
    name: str | None = None  # Optional company display-name override from the input.

    @property
    def key(self) -> str:
        """Stable identity used for de-duplication and monitoring state."""
        return f"{self.ats}:{self.slug.lower()}"

    @property
    def label(self) -> str:
        return f"{self.ats}/{self.slug}"


@dataclass
class JobDraft:
    """A job as parsed from an ATS response, before filtering and output formatting.

    Adapters fill what their ATS provides; the pipeline derives the rest (countries,
    seniority, workplace fallback) and formats the final dataset record.
    """

    native_id: str
    title: str
    company_name: str | None = None
    department: str | None = None
    team: str | None = None
    location: str | None = None
    locations: list[str] = field(default_factory=list)
    country_codes: list[str] = field(default_factory=list)  # ISO 3166-1 alpha-2 given by the ATS
    location_hints: list[str] = field(default_factory=list)  # extra place names used for filtering
    workplace_type: str | None = None  # "remote" | "hybrid" | "onsite"
    employment_type: str | None = None
    seniority_hint: str | None = None  # level stated by the ATS itself (normalized)
    posted_at: str | None = None  # ISO 8601 UTC
    updated_at: str | None = None  # ISO 8601 UTC
    job_url: str | None = None
    apply_url: str | None = None
    description_html: str | None = None
    salary: dict[str, Any] | None = None
    detail_ref: Any = None  # adapter-private data needed to fetch the full description
    # Facts the listing does not show completely (PENDING_*); the adapter's detail request fills them and clears
    # this set. Filters that depend on a pending fact are decided after the detail request.
    pending: set[str] = field(default_factory=set)
    min_age_days: int | None = None  # posting date unknown, but the job is at least this old (Workday "30+ days ago")

    # Derived by the pipeline (see pipeline.prepare_draft).
    countries: list[str] = field(default_factory=list)
    recheck: bool = False  # passed the filters provisionally; checked again after its detail request


class ScrapeError(Exception):
    """A per-company failure with a message that is safe to show to the user."""


class BoardNotFoundError(ScrapeError):
    """The ATS says the board/company does not exist."""
