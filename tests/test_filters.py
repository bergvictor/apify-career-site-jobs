from datetime import UTC, datetime

from src.filters import JobFilter
from src.models import JobDraft
from src.pipeline import prepare_draft

NOW = datetime(2026, 10, 11, 12, 0, tzinfo=UTC)


def job(title: str = "Software Engineer", **kwargs) -> JobDraft:
    draft = JobDraft(native_id="1", title=title, **kwargs)
    return prepare_draft(draft)


def test_no_filters_keeps_everything() -> None:
    f = JobFilter(now=NOW)
    assert not f.active
    assert f.matches(job())


def test_title_keywords_any_match_case_and_accent_insensitive() -> None:
    f = JobFilter(title_keywords=["engineer", "Utvikler"], now=NOW)
    assert f.matches(job("Senior Software ENGINEER"))
    assert f.matches(job("Backend-utvikler"))
    assert not f.matches(job("Account Executive"))


def test_short_keywords_match_whole_words_only() -> None:
    f = JobFilter(title_keywords=["AI", "QA"], now=NOW)
    assert f.matches(job("AI Engineer"))
    assert f.matches(job("Engineer, QA Automation"))
    assert not f.matches(job("Maintenance Technician"))  # contains "ai" inside a word
    assert not f.matches(job("Aquatics Lead"))


def test_exclude_keywords() -> None:
    f = JobFilter(exclude_title_keywords=["intern", "sales"], now=NOW)
    assert f.matches(job("Software Engineer"))
    assert not f.matches(job("Software Engineering Intern"))
    assert not f.matches(job("Sales Manager"))


def test_locations_by_text_and_by_country() -> None:
    oslo = job(location="Oslo", locations=["Oslo"])
    lever_style = job(location="London", locations=["London"], country_codes=["GB"])
    berlin = job(location="Berlin, Germany", locations=["Berlin, Germany"])
    assert JobFilter(locations=["oslo"], now=NOW).matches(oslo)
    assert JobFilter(locations=["Norway"], now=NOW).matches(oslo)  # Oslo -> NO via the city table
    assert JobFilter(locations=["Norge"], now=NOW).matches(oslo)  # native country names work too
    assert JobFilter(locations=["UK"], now=NOW).matches(lever_style)
    assert JobFilter(locations=["United Kingdom"], now=NOW).matches(lever_style)
    assert not JobFilter(locations=["Norway", "Sweden"], now=NOW).matches(berlin)
    assert JobFilter(locations=["Stockholm", "Germany"], now=NOW).matches(berlin)


def test_short_location_terms_are_whole_words() -> None:
    f = JobFilter(locations=["NO"], now=NOW)
    assert f.matches(job(location="Oslo, NO", locations=["Oslo, NO"]))
    assert not f.matches(job(location="Nottingham", locations=["Nottingham"]))


def test_remote_only() -> None:
    f = JobFilter(remote_only=True, now=NOW)
    assert f.matches(job(location="Remote - Germany", locations=["Remote - Germany"]))
    assert f.matches(job(workplace_type="remote"))
    assert not f.matches(job(workplace_type="hybrid"))
    assert not f.matches(job(location="Oslo"))


def test_remote_location_term_matches_remote_jobs() -> None:
    assert JobFilter(locations=["Remote"], now=NOW).matches(job(location="Berlin", workplace_type="remote"))


def test_posted_within_days() -> None:
    f = JobFilter(posted_within_days=7, now=NOW)
    assert f.matches(job(posted_at="2026-10-08T00:00:00Z"))
    assert not f.matches(job(posted_at="2026-09-01T00:00:00Z"))
    assert f.matches(job(updated_at="2026-10-10T00:00:00Z"))  # falls back to updatedAt
    assert not f.matches(job())  # no date at all
