"""Actor input parsing and validation (defaults mirror .actor/input_schema.json)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

DESCRIPTION_FORMATS = ("text", "html", "both", "none")
MAX_CONCURRENCY_LIMIT = 20
_MONITORING_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


class InputError(ValueError):
    """The input cannot be used at all (the run fails with this message)."""


@dataclass
class RunConfig:
    start_urls: list[str] = field(default_factory=list)
    url_lists: list[str] = field(default_factory=list)  # requestsFromUrl entries (remote text files with URLs)
    companies: list[Any] = field(default_factory=list)
    description_format: str = "text"
    title_keywords: list[str] = field(default_factory=list)
    exclude_title_keywords: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    remote_only: bool = False
    posted_within_days: int | None = None
    max_jobs_per_company: int | None = None
    only_new_jobs: bool = False
    monitoring_id: str = "default"
    redact_contacts: bool = True
    max_concurrency: int = 5
    warnings: list[str] = field(default_factory=list)

    @property
    def want_description(self) -> bool:
        return self.description_format != "none"


def _string_list(value: Any) -> list[str]:
    """Accept a list of strings, or one string separated by commas/new lines."""
    if value is None:
        return []
    items = re.split(r"[,\n]", value) if isinstance(value, str) else value if isinstance(value, list) else []
    out: list[str] = []
    for item in items:
        if isinstance(item, (str, int, float)) and not isinstance(item, bool):
            text = str(item).strip()
            if text and text not in out:
                out.append(text)
    return out


def _bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "1", "yes"):
        return True
    if isinstance(value, str) and value.strip().lower() in ("false", "0", "no"):
        return False
    return default


def _positive_int(value: Any, name: str, warnings: list[str], maximum: int | None = None) -> int | None:
    if value is None or value == "":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        warnings.append(f"Ignored {name}={value!r}: not a whole number.")
        return None
    if number < 1:
        return None
    if maximum is not None and number > maximum:
        warnings.append(f"{name} capped at {maximum}.")
        return maximum
    return number


def parse_input(raw: Any) -> RunConfig:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise InputError("The input must be a JSON object.")
    cfg = RunConfig()
    warnings = cfg.warnings

    for entry in raw.get("startUrls") or []:
        if isinstance(entry, str):
            url = entry.strip()
        elif isinstance(entry, dict):
            if entry.get("requestsFromUrl"):
                cfg.url_lists.append(str(entry["requestsFromUrl"]).strip())
                continue
            url = str(entry.get("url") or "").strip()
        else:
            url = ""
        if url and url not in cfg.start_urls:
            cfg.start_urls.append(url)
    if raw.get("startUrls") and not isinstance(raw.get("startUrls"), list):
        raise InputError("startUrls must be a list of URLs.")

    companies = raw.get("companies") or []
    if not isinstance(companies, list):
        raise InputError('companies must be a list such as [{"ats": "greenhouse", "slug": "figma"}].')
    cfg.companies = companies

    fmt = str(raw.get("descriptionFormat") or "text").strip().lower()
    if fmt not in DESCRIPTION_FORMATS:
        warnings.append(f"Unknown descriptionFormat {fmt!r}; using 'text'.")
        fmt = "text"
    cfg.description_format = fmt

    cfg.title_keywords = _string_list(raw.get("titleKeywords"))
    cfg.exclude_title_keywords = _string_list(raw.get("excludeTitleKeywords"))
    cfg.locations = _string_list(raw.get("locations"))
    cfg.remote_only = _bool(raw.get("remoteOnly"), False)
    cfg.posted_within_days = _positive_int(raw.get("postedWithinDays"), "postedWithinDays", warnings, maximum=3650)
    cfg.max_jobs_per_company = _positive_int(raw.get("maxJobsPerCompany"), "maxJobsPerCompany", warnings)
    cfg.only_new_jobs = _bool(raw.get("onlyNewJobs"), False)
    cfg.redact_contacts = _bool(raw.get("redactContacts"), True)
    cfg.max_concurrency = _positive_int(raw.get("maxConcurrency"), "maxConcurrency", warnings, maximum=MAX_CONCURRENCY_LIMIT) or 5

    monitoring_id = str(raw.get("monitoringId") or "default").strip()
    if not _MONITORING_ID.match(monitoring_id):
        raise InputError("monitoringId may only contain letters, digits, '-' and '_' (max 40 characters).")
    cfg.monitoring_id = monitoring_id

    if not cfg.start_urls and not cfg.url_lists and not cfg.companies:
        raise InputError(
            "Nothing to scrape: add at least one job-board or careers-page URL to 'startUrls', "
            'or a company to \'companies\' (e.g. {"ats": "greenhouse", "slug": "figma"}).'
        )
    return cfg
