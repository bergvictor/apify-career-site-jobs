"""Per-ATS parsing from recorded (trimmed) public API responses, plus adapter behavior over mocked HTTP."""

import logging

import pytest

from src.ats import ADAPTERS, FetchContext
from src.ats import ashby, easycruit, greenhouse, lever, personio, recruitee, smartrecruiters, teamtailor, workable
from src.models import BoardNotFoundError, ScrapeError, Target
from tests.support import Router, add_ats_routes, fixture_bytes, fixture_json, html_head, make_http

LOG = logging.getLogger("test")


def ctx(http, want_description: bool = True) -> FetchContext:
    return FetchContext(http=http, want_description=want_description, log=LOG)


async def collect(adapter, target, context):
    drafts = []
    async for page in adapter.iter_pages(target, context):
        drafts.extend(page)
    return drafts


# --- Greenhouse ------------------------------------------------------------------------------------

def test_greenhouse_parsing() -> None:
    jobs = greenhouse.parse_jobs(fixture_json("greenhouse_jobs.json"), Target("greenhouse", "figma"), include_description=True)
    assert len(jobs) == 3
    first = jobs[0]
    assert first.native_id == "5426468004"
    assert first.title == "Account Executive, Enterprise"
    assert first.company_name == "Figma"
    assert first.department == "Sales"
    assert first.locations == ["San Francisco, CA", "New York, NY", "United States"]
    assert first.posted_at == "2025-01-28T23:57:29Z"  # first_published, converted to UTC
    assert first.updated_at == "2026-07-22T09:37:08Z"
    assert first.salary == {"min": 165000, "max": 190000, "currency": "USD", "interval": "year", "text": None}
    assert first.description_html.startswith("<div")  # entity-escaped HTML was decoded
    # custom metadata fields map to employment and workplace type
    assert (jobs[1].employment_type, jobs[1].workplace_type) == ("full-time", "remote")
    # EU-hosted boards are served by the same API and keep their EU job URLs
    assert jobs[2].job_url.startswith("https://job-boards.eu.greenhouse.io/jetbrains/")


def test_greenhouse_without_description() -> None:
    jobs = greenhouse.parse_jobs(fixture_json("greenhouse_jobs.json"), Target("greenhouse", "figma"), include_description=False)
    assert all(job.description_html is None for job in jobs)


def test_greenhouse_rejects_unexpected_payload() -> None:
    with pytest.raises(ScrapeError):
        greenhouse.parse_jobs({"error": "x"}, Target("greenhouse", "figma"), include_description=True)


async def test_greenhouse_requests_content_and_pay_only_when_needed() -> None:
    router = add_ats_routes(Router())
    async with make_http(router) as http:
        await collect(ADAPTERS["greenhouse"], Target("greenhouse", "figma"), ctx(http, want_description=False))
    query = router.requests[0].url.params
    assert query.get("pay_transparency") == "true" and "content" not in query


# --- Lever -----------------------------------------------------------------------------------------

def test_lever_parsing() -> None:
    jobs = lever.parse_postings(fixture_json("lever_postings.json"), Target("lever", "spotify"), include_description=True)
    android, advocacy = jobs
    assert android.title == "Android Engineer - Experience"
    assert (android.department, android.team) == ("Engineering", "Experience")
    assert android.locations == ["London", "Stockholm"]
    assert android.country_codes == ["GB"]
    assert android.workplace_type == "hybrid"
    assert android.employment_type == "full-time"  # "Permanent"
    assert android.posted_at == "2026-06-23T11:29:45Z"  # epoch milliseconds
    assert android.apply_url.endswith("/apply")
    assert "<h3>What You'll Do</h3><ul>" in android.description_html  # lists become headed bullet lists
    assert advocacy.salary == {"min": 70000, "max": 110000, "currency": "USD", "interval": "year", "text": None}


async def test_lever_falls_back_to_eu_and_reads_company_name() -> None:
    router = Router()
    router.add(r"^https://api\.lever\.co/v0/postings/acme$", [])  # global instance answers with an empty list
    router.add(r"^https://api\.eu\.lever\.co/v0/postings/acme$", fixture_bytes("lever_postings.json"))
    router.add(r"^https://jobs\.eu\.lever\.co/acme$", html_head("Acme jobs"))
    async with make_http(router) as http:
        jobs = await collect(ADAPTERS["lever"], Target("lever", "acme"), ctx(http))
    assert len(jobs) == 2
    assert {job.company_name for job in jobs} == {"Acme"}


async def test_lever_not_found_in_any_region() -> None:
    router = Router().add(r"lever\.co/v0/postings/nope$", 404)
    async with make_http(router) as http:
        with pytest.raises(BoardNotFoundError):
            await collect(ADAPTERS["lever"], Target("lever", "nope"), ctx(http))


async def test_lever_existing_board_without_jobs() -> None:
    router = Router()
    router.add(r"^https://api\.lever\.co/v0/postings/quiet$", [])
    router.add(r"^https://api\.eu\.lever\.co/v0/postings/quiet$", 404)
    async with make_http(router) as http:
        assert await collect(ADAPTERS["lever"], Target("lever", "quiet"), ctx(http)) == []


# --- Ashby -----------------------------------------------------------------------------------------

def test_ashby_parsing_skips_unlisted_and_reads_compensation() -> None:
    jobs = ashby.parse_jobs(fixture_json("ashby_board.json"), Target("ashby", "linear"), include_description=True)
    assert [job.title for job in jobs] == ["Senior / Staff Fullstack Engineer", "Security Engineer, Cloud"]
    linear, ramp = jobs
    assert (linear.workplace_type, linear.employment_type) == ("remote", "full-time")
    assert ramp.locations == ["New York, NY (HQ)", "Remote (Canada)", "Remote (US)", "Miami, FL"]
    assert ramp.country_codes == ["US", "CA"]
    assert ramp.salary == {"min": 211400, "max": 290600, "currency": "USD", "interval": "year", "text": "$211.4K – $290.6K • Offers Equity"}


async def test_ashby_not_found() -> None:
    router = Router().add(r"api\.ashbyhq\.com/posting-api/job-board/nope$", (404, b"Not Found"))
    async with make_http(router) as http:
        with pytest.raises(BoardNotFoundError):
            await collect(ADAPTERS["ashby"], Target("ashby", "nope"), ctx(http))


# --- SmartRecruiters --------------------------------------------------------------------------------

def test_smartrecruiters_listing() -> None:
    jobs = smartrecruiters.parse_listing(fixture_json("smartrecruiters_postings.json")["content"], Target("smartrecruiters", "BoschGroup"))
    first = jobs[0]
    assert first.title == "APONTADOR DE PRODUÇÃO (36158)"
    assert first.company_name == "Bosch Group"
    assert first.location == "Curitiba, PR, Brazil"
    assert first.country_codes == ["BR"]
    assert first.workplace_type == "onsite"
    assert first.employment_type == "full-time"
    assert first.seniority_hint == "junior"  # experienceLevel entry_level
    assert first.job_url == "https://jobs.smartrecruiters.com/BoschGroup/744000154830680"
    assert first.description_html is None  # needs the detail request


def test_smartrecruiters_detail_never_copies_creator() -> None:
    job = smartrecruiters.parse_listing(fixture_json("smartrecruiters_postings.json")["content"], Target("smartrecruiters", "BoschGroup"))[0]
    smartrecruiters.apply_detail(job, fixture_json("smartrecruiters_posting_detail.json"))
    assert "<h3>Descrição da vaga</h3>" in job.description_html
    assert job.job_url.startswith("https://jobs.smartrecruiters.com/BoschGroup/744000154830680-")
    assert "Jane Recruiter" not in repr(job)


async def test_smartrecruiters_paginates() -> None:
    page1 = fixture_json("smartrecruiters_postings.json")
    page1 = {**page1, "totalFound": 3, "limit": 2}
    page2 = {**page1, "offset": 2, "content": page1["content"][:1]}
    router = Router()
    router.add(r"companies/Acme/postings$", page1, page2)
    async with make_http(router) as http:
        jobs = await collect(ADAPTERS["smartrecruiters"], Target("smartrecruiters", "Acme"), ctx(http, want_description=False))
    assert len(jobs) == 3
    assert [r.url.params["offset"] for r in router.requests] == ["0", "2"]


# --- Recruitee -------------------------------------------------------------------------------------

def test_recruitee_parsing() -> None:
    jobs = recruitee.parse_offers(fixture_json("recruitee_offers.json"), Target("recruitee", "o2h"), include_description=True)
    onsite, remote = jobs
    assert onsite.company_name == "o2h Group"
    assert onsite.workplace_type == "onsite"
    assert onsite.country_codes == ["IN"]
    assert onsite.posted_at == "2026-07-07T05:27:01Z"
    assert "<h3>Requirements</h3>" in onsite.description_html
    assert remote.workplace_type == "remote"
    assert remote.employment_type == "part-time"
    assert remote.salary == {"min": 60000, "max": 75000, "currency": "EUR", "interval": "year", "text": None}
    assert "mailbox" not in repr(jobs) and "job.t71od" not in repr(jobs)  # the per-job inbox address is not kept


# --- Workable --------------------------------------------------------------------------------------

def test_workable_parsing() -> None:
    jobs = workable.parse_widget(fixture_json("workable_widget.json"), Target("workable", "careers"), include_description=True)
    renewals = jobs[0]
    assert renewals.native_id == "94F9E30E22"
    assert renewals.company_name == "Workable"
    assert renewals.location == "Athens, Greece"
    assert renewals.country_codes == ["GR"]
    assert renewals.posted_at == "2026-10-06T00:00:00Z"
    assert renewals.seniority_hint == "junior"  # "Entry level"
    assert renewals.apply_url == "https://apply.workable.com/j/94F9E30E22/apply"


# --- Personio --------------------------------------------------------------------------------------

def test_personio_parsing() -> None:
    jobs = personio.parse_feed(fixture_bytes("personio_feed.xml"), Target("personio", "junglueck", "de"), include_description=True)
    first = jobs[0]
    assert first.native_id == "760286"
    assert first.title == "(Senior) Produktentwickler (m/w/d) Kosmetik"
    assert first.department == "Produkt & Supply Chain"
    assert first.locations == ["München"]
    assert first.employment_type == "full-time"
    assert first.job_url == "https://junglueck.jobs.personio.de/job/760286"
    assert "<h3>Deine Aufgaben</h3>" in first.description_html


def test_personio_rejects_html_error_page() -> None:
    with pytest.raises(ScrapeError):
        personio.parse_feed(b"<html><body>Not found</body></html>", Target("personio", "x", "de"), include_description=True)


async def test_personio_company_name_from_page_title() -> None:
    router = add_ats_routes(Router())
    async with make_http(router) as http:
        jobs = await collect(ADAPTERS["personio"], Target("personio", "junglueck", "de"), ctx(http))
    assert {job.company_name for job in jobs} == {"junglück GmbH"}


# --- Teamtailor ------------------------------------------------------------------------------------

def test_teamtailor_parsing() -> None:
    jobs = teamtailor.parse_feed(fixture_bytes("teamtailor_feed.rss"), Target("teamtailor", "career"), include_description=True)
    first = jobs[0]
    assert first.native_id == "8118064"
    assert first.company_name == "Teamtailor"
    assert (first.department, first.team) == ("Sales", "Account Executive")
    assert first.location == "London, United Kingdom"
    assert first.country_codes == ["GB"]
    assert first.workplace_type == "hybrid"
    assert first.posted_at == "2026-07-24T07:05:16Z"  # RFC 822 pubDate with +0200
    assert first.apply_url.endswith("/applications/new")


async def test_teamtailor_paginates_with_offset() -> None:
    feed = fixture_bytes("teamtailor_feed.rss").decode("utf-8")
    item = feed.split("<item>")[1].split("</item>")[0]
    many = "".join(f"<item>{item.replace('8118064', str(1000 + n))}</item>" for n in range(teamtailor.PAGE_SIZE))
    full_page = feed.split("<item>")[0] + many + "</channel></rss>"
    router = Router()
    router.add(r"jobs\.example\.com/jobs\.rss$", full_page.encode(), fixture_bytes("teamtailor_feed.rss"))
    async with make_http(router) as http:
        jobs = await collect(ADAPTERS["teamtailor"], Target("teamtailor", "jobs.example.com"), ctx(http))
    assert len(jobs) == teamtailor.PAGE_SIZE + 2
    assert [r.url.params["offset"] for r in router.requests] == ["0", "100"]


async def test_teamtailor_not_found() -> None:
    router = Router().add(r"gone\.teamtailor\.com/jobs\.rss$", 404)
    async with make_http(router) as http:
        with pytest.raises(BoardNotFoundError):
            await collect(ADAPTERS["teamtailor"], Target("teamtailor", "gone"), ctx(http))


# --- EasyCruit -------------------------------------------------------------------------------------

def test_easycruit_list_and_detail() -> None:
    jobs = easycruit.parse_list(fixture_bytes("easycruit_list.xml"), Target("easycruit", "kongsberg"))
    first = jobs[0]
    assert first.native_id == "3635537"
    assert first.title == "Supply Chain Associate"
    assert first.company_name == "Kongsberg Discovery Canada, Ltd."
    assert first.location == "Port Coquitlam, BC, Canada"
    assert first.country_codes == ["CA"]
    assert first.employment_type == "full-time"
    assert first.posted_at == "2026-10-05T00:00:00Z"
    description = easycruit.parse_detail_description(fixture_bytes("easycruit_vacancy.xml"))
    assert description.startswith("<p>")
    assert "Privacy" not in description  # department privacy policy is not part of the job text


async def test_easycruit_enrich_loads_description_but_not_contact_persons() -> None:
    router = add_ats_routes(Router())
    adapter = ADAPTERS["easycruit"]
    async with make_http(router) as http:
        context = ctx(http)
        jobs = await collect(adapter, Target("easycruit", "kongsberg"), context)
        await adapter.enrich(jobs[0], Target("easycruit", "kongsberg"), context)
    assert jobs[0].description_html
    assert "Kari Nordmann" not in jobs[0].description_html  # ContactPersons block is ignored
