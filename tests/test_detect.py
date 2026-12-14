import pytest

from src.detect import detect_target, normalize_url, target_from_company


@pytest.mark.parametrize(
    ("url", "ats", "slug", "region"),
    [
        # Greenhouse (US + EU hosts, API, embed script, job URLs)
        ("https://boards.greenhouse.io/figma", "greenhouse", "figma", None),
        ("https://boards.greenhouse.io/figma/jobs/5426468004?gh_jid=5426468004", "greenhouse", "figma", None),
        ("https://job-boards.greenhouse.io/greenhouse", "greenhouse", "greenhouse", None),
        ("https://job-boards.eu.greenhouse.io/jetbrains", "greenhouse", "jetbrains", None),
        ("https://boards-api.greenhouse.io/v1/boards/discord/jobs?content=true", "greenhouse", "discord", None),
        ("https://boards.greenhouse.io/embed/job_board/js?for=acme", "greenhouse", "acme", None),
        ("https://boards.eu.greenhouse.io/embed/job_board?for=ANS&b=https://ans.co.uk", "greenhouse", "ANS", None),
        # Lever (global + EU)
        ("https://jobs.lever.co/spotify", "lever", "spotify", None),
        ("https://jobs.lever.co/spotify/2193db3f-77c5-43b8-b030-8f92c9882bf1/apply", "lever", "spotify", None),
        ("https://jobs.eu.lever.co/lever", "lever", "lever", "eu"),
        ("https://api.eu.lever.co/v0/postings/lever?mode=json", "lever", "lever", "eu"),
        ("https://api.lever.co/v0/postings/palantir?mode=json", "lever", "palantir", None),
        # Ashby
        ("https://jobs.ashbyhq.com/linear", "ashby", "linear", None),
        ("https://jobs.ashbyhq.com/Linear/d3bc1ced-3ce4-4086-a050-555055dbb1ff", "ashby", "Linear", None),
        ("https://api.ashbyhq.com/posting-api/job-board/ramp?includeCompensation=true", "ashby", "ramp", None),
        ("https://jobs.ashbyhq.com/Some%20Company", "ashby", "Some Company", None),
        # SmartRecruiters
        ("https://careers.smartrecruiters.com/BoschGroup", "smartrecruiters", "BoschGroup", None),
        ("https://jobs.smartrecruiters.com/BoschGroup/744000154830680-apontador", "smartrecruiters", "BoschGroup", None),
        ("https://api.smartrecruiters.com/v1/companies/Visa/postings", "smartrecruiters", "Visa", None),
        # Recruitee, Workable, Personio, Teamtailor, EasyCruit
        ("https://o2h.recruitee.com/", "recruitee", "o2h", None),
        ("https://o2h.recruitee.com/o/seniorprincipal-scientist-analytical", "recruitee", "o2h", None),
        ("https://apply.workable.com/careers/", "workable", "careers", None),
        ("https://apply.workable.com/api/v1/widget/accounts/huggingface?details=true", "workable", "huggingface", None),
        ("https://acme.workable.com", "workable", "acme", None),
        ("https://junglueck.jobs.personio.de/", "personio", "junglueck", "de"),
        ("https://deskbird.jobs.personio.com/job/2759612?language=en", "personio", "deskbird", "com"),
        ("https://career.teamtailor.com/jobs", "teamtailor", "career", None),
        ("https://acme.na.teamtailor.com/jobs/1-x", "teamtailor", "acme.na.teamtailor.com", None),
        ("https://kongsberg.easycruit.com/vacancy/3635537/207873", "easycruit", "kongsberg", None),
        # Missing scheme
        ("boards.greenhouse.io/figma", "greenhouse", "figma", None),
        ("//jobs.lever.co/acme", "lever", "acme", None),
    ],
)
def test_detects_ats_boards(url: str, ats: str, slug: str, region: str | None) -> None:
    target = detect_target(url)
    assert target is not None, url
    assert (target.ats, target.slug, target.region) == (ats, slug, region)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.greenhouse.io/",  # vendor marketing site, not a board
        "https://www.teamtailor.com/en/",
        "https://app.teamtailor.com/login",
        "https://www.recruitee.com/",
        "https://www.workable.com/pricing",
        "https://apply.workable.com/j/94F9E30E22",  # job short link without the account name
        "https://www.personio.com/careers/",
        "https://example.com/careers",
        "https://jobs.lever.co/",
        "mailto:jobs@example.com",
        "not a url",
        "",
    ],
)
def test_ignores_non_board_urls(url: str) -> None:
    assert detect_target(url) is None


def test_target_key_is_case_insensitive() -> None:
    assert detect_target("https://jobs.ashbyhq.com/Linear").key == detect_target("https://jobs.ashbyhq.com/linear").key


def test_normalize_url() -> None:
    assert normalize_url("example.com/careers") == "https://example.com/careers"
    assert normalize_url("ftp://example.com") is None
    assert normalize_url("localhost") is None


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        ({"ats": "greenhouse", "slug": "figma"}, ("greenhouse", "figma", None, None)),
        ({"ats": "Lever", "slug": "spotify", "name": "Spotify"}, ("lever", "spotify", None, "Spotify")),
        ({"ats": "lever-eu", "slug": "lever"}, ("lever", "lever", "eu", None)),
        ({"ats": "personio", "slug": "junglueck"}, ("personio", "junglueck", "de", None)),
        ({"ats": "teamtailor", "slug": "jobs.tibber.com"}, ("teamtailor", "jobs.tibber.com", None, None)),
        ({"ats": "smartrecruiters", "slug": "https://careers.smartrecruiters.com/BoschGroup"}, ("smartrecruiters", "BoschGroup", None, None)),
    ],
)
def test_company_entries(entry: dict, expected: tuple) -> None:
    target = target_from_company(entry)
    assert target is not None
    assert (target.ats, target.slug, target.region, target.name) == expected


@pytest.mark.parametrize(
    "entry",
    [
        {"ats": "workday", "slug": "acme"},  # unsupported ATS
        {"ats": "greenhouse"},  # no slug
        {"ats": "greenhouse", "slug": "bad slug/with spaces"},
        {"ats": "lever", "slug": "https://boards.greenhouse.io/figma"},  # URL of a different ATS
        "greenhouse:figma",
    ],
)
def test_invalid_company_entries(entry: object) -> None:
    assert target_from_company(entry) is None  # type: ignore[arg-type]
