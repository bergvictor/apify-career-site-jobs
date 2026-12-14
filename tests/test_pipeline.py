"""End-to-end runs of the Runner over all 9 ATS with mocked HTTP, a fake charge-limited sink and fake storage."""

import json
import logging
import re
from datetime import UTC, datetime

from src.config import parse_input
from src.runner import STATE_KEY, Runner
from tests.support import ALL_ATS_COMPANIES, FakeKV, FakeSink, Router, add_ats_routes, fixture_bytes, fixture_json, make_http

LOG = logging.getLogger("test")
NOW = datetime(2026, 10, 11, 12, 0, tzinfo=UTC)
EXPECTED_TOTAL = 19  # jobs in the fixtures (Ashby's unlisted job excluded)
RECORD_KEYS = [
    "id", "atsJobId", "ats", "company", "companySlug", "title", "department", "team", "location", "locations",
    "country", "countries", "workplaceType", "isRemote", "employmentType", "seniority", "postedAt", "updatedAt",
    "jobUrl", "applyUrl", "salary", "description", "sourceUrl", "scrapedAt",
]
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


async def run(raw_input: dict, *, router: Router | None = None, sink: FakeSink | None = None, seen_kv=None, state_kv=None):
    router = router or add_ats_routes(Router())
    sink = sink or FakeSink()
    async with make_http(router) as http:
        runner = Runner(parse_input(raw_input), http=http, sink=sink, log=LOG, seen_kv=seen_kv, state_kv=state_kv, now=NOW)
        outcome = await runner.run()
    return outcome, sink, router


async def test_all_supported_ats_end_to_end() -> None:
    outcome, sink, router = await run({"companies": ALL_ATS_COMPANIES})
    assert not outcome.failed
    assert router.unmatched == []
    summary = outcome.summary
    assert summary["companiesSucceeded"] == 9 and summary["companiesFailed"] == 0
    assert summary["jobsPushed"] == len(sink.items) == EXPECTED_TOTAL
    assert {item["ats"] for item in sink.items} == {c["ats"] for c in ALL_ATS_COMPANIES}
    assert len({item["id"] for item in sink.items}) == EXPECTED_TOTAL
    for item in sink.items:
        assert list(item) == RECORD_KEYS
        assert item["title"] and item["company"] and item["jobUrl"].startswith("https://")
        assert item["seniority"] in ("intern", "junior", "mid", "senior", "lead", "manager", "director", "executive")
        assert item["postedAt"] is None or ISO.match(item["postedAt"])
        assert item["scrapedAt"] == "2026-10-11T12:00:00Z"
        if item["id"] == "smartrecruiters:boschgroup:744000154830479":
            assert item["description"] is None  # its detail request returns 404 (unpublished meanwhile): job kept
            continue
        assert item["description"] and "<" not in item["description"] and "&nbsp;" not in item["description"]
    by_ats = {item["ats"]: item for item in sink.items}
    assert by_ats["lever"]["company"] == "Spotify"  # from the board page title
    assert by_ats["ashby"]["company"] == "Linear"
    assert outcome.status_message.startswith(f"Saved {EXPECTED_TOTAL} jobs from 9 of 9 companies")


async def test_contacts_are_redacted_and_personal_fields_never_output() -> None:
    outcome, sink, _ = await run({"companies": ALL_ATS_COMPANIES})
    dump = json.dumps(sink.items, ensure_ascii=False)
    for secret in ("jane.doe@example.com", "+47 912 34 567", "recrutamento@example.com", "3333-4444",
                   "ola.nordmann@example.com", "+49 89 1234 5678", "kari.nordmann@example.com", "22 33 44 55",
                   "Jane Recruiter", "Kari Nordmann", "job.t71od@o2h.recruitee.com"):
        assert secret not in dump, secret
    assert "[email redacted]" in dump and "[phone redacted]" in dump
    assert outcome.summary["contactsRedacted"]["emails"] >= 4


async def test_redaction_can_be_turned_off() -> None:
    _, sink, _ = await run({"companies": [{"ats": "greenhouse", "slug": "figma"}], "redactContacts": False})
    assert any("jane.doe@example.com" in (item["description"] or "") for item in sink.items)


async def test_html_and_both_description_formats() -> None:
    def account_exec(items):
        return next(item for item in items if item["atsJobId"] == "5426468004")

    _, sink, _ = await run({"companies": [{"ats": "greenhouse", "slug": "figma"}], "descriptionFormat": "html"})
    first = account_exec(sink.items)
    assert first["description"].startswith("<div><p>") and "style=" not in first["description"]
    assert "jane.doe@example.com" not in first["description"] and "[email redacted]" in first["description"]
    _, sink, _ = await run({"companies": [{"ats": "greenhouse", "slug": "figma"}], "descriptionFormat": "both"})
    first = account_exec(sink.items)
    assert "<" not in first["description"] and first["descriptionHtml"].startswith("<div>")
    assert list(first)[list(first).index("description") + 1] == "descriptionHtml"


async def test_description_none_skips_detail_requests() -> None:
    _, sink, router = await run({
        "companies": [{"ats": "smartrecruiters", "slug": "BoschGroup"}, {"ats": "easycruit", "slug": "kongsberg"}],
        "descriptionFormat": "none",
    })
    assert len(sink.items) == 4 and all(item["description"] is None for item in sink.items)
    assert not any(re.search(r"postings/\d+$|vacancy/\d+\.xml$", url.split("?")[0]) for url in router.urls())


async def test_filters_run_before_detail_requests() -> None:
    _, sink, router = await run({"companies": [{"ats": "smartrecruiters", "slug": "BoschGroup"}], "titleKeywords": ["apontador"]})
    assert [item["title"] for item in sink.items] == ["APONTADOR DE PRODUÇÃO (36158)"]
    detail_requests = [u for u in router.urls() if re.search(r"postings/\d+$", u)]
    assert detail_requests == ["https://api.smartrecruiters.com/v1/companies/BoschGroup/postings/744000154830680"]


async def test_filters_location_remote_and_date() -> None:
    _, sink, _ = await run({"companies": ALL_ATS_COMPANIES, "locations": ["Norway", "United Kingdom"]})
    assert sink.items and all({"NO", "GB"} & set(item["countries"]) for item in sink.items)
    _, sink, _ = await run({"companies": ALL_ATS_COMPANIES, "remoteOnly": True})
    assert sink.items and all(item["workplaceType"] == "remote" for item in sink.items)
    _, sink, _ = await run({"companies": ALL_ATS_COMPANIES, "postedWithinDays": 30})
    assert sink.items and all(item["postedAt"] >= "2026-09-11" for item in sink.items)


async def test_max_jobs_per_company_keeps_newest() -> None:
    _, sink, _ = await run({"companies": ALL_ATS_COMPANIES, "maxJobsPerCompany": 1})
    assert len(sink.items) == 9
    figma = next(item for item in sink.items if item["ats"] == "greenhouse")
    assert figma["postedAt"] == "2026-08-10T14:16:33Z"  # the newest of the three Greenhouse fixture jobs


async def test_only_new_jobs_across_runs() -> None:
    kv = FakeKV()
    config = {"companies": ALL_ATS_COMPANIES, "onlyNewJobs": True, "monitoringId": "daily-test"}
    outcome, sink, _ = await run(config, seen_kv=kv)
    assert len(sink.items) == EXPECTED_TOTAL

    outcome, sink, _ = await run(config, seen_kv=kv)
    assert sink.items == []
    assert outcome.summary["jobsAlreadySeen"] == EXPECTED_TOTAL
    assert not outcome.failed and "already seen" in outcome.status_message

    # a new Workable job appears on the board
    widget = fixture_json("workable_widget.json")
    new_job = dict(widget["jobs"][0], shortcode="NEW0000001", title="Brand New Role")
    widget["jobs"].append(new_job)
    router = add_ats_routes(Router()).add(r"apply\.workable\.com/api/v1/widget/accounts/careers$", widget)
    outcome, sink, _ = await run(config, router=router, seen_kv=kv)
    assert [item["title"] for item in sink.items] == ["Brand New Role"]

    # another monitoring id starts from scratch
    _, sink, _ = await run({**config, "monitoringId": "other"}, seen_kv=kv)
    assert len(sink.items) == EXPECTED_TOTAL


async def test_charge_limit_stops_cleanly_and_remembers_only_delivered_jobs() -> None:
    kv = FakeKV()
    config = {"companies": ALL_ATS_COMPANIES, "onlyNewJobs": True, "maxConcurrency": 1}
    outcome, sink, _ = await run(config, sink=FakeSink(budget=4), seen_kv=kv)
    assert len(sink.items) == 4
    assert not outcome.failed
    assert outcome.summary["chargeLimitReached"] is True
    assert outcome.summary["companiesSkipped"] >= 1
    assert "maximum charge limit" in outcome.status_message
    # the next run (with budget) delivers exactly the remaining jobs - nothing is lost or duplicated
    _, sink2, _ = await run(config, sink=FakeSink(), seen_kv=kv)
    assert len(sink2.items) == EXPECTED_TOTAL - 4
    assert not {i["id"] for i in sink.items} & {i["id"] for i in sink2.items}


async def test_one_bad_company_does_not_fail_the_run() -> None:
    router = add_ats_routes(Router())
    router.add(r"boards-api\.greenhouse\.io/v1/boards/ghost/jobs$", (404, {"status": 404, "error": "Job not found"}))
    router.add(r"api\.ashbyhq\.com/posting-api/job-board/broken$", 503)
    outcome, sink, _ = await run(
        {"companies": [{"ats": "greenhouse", "slug": "ghost"}, {"ats": "ashby", "slug": "broken"}, {"ats": "workable", "slug": "careers"}]},
        router=router,
    )
    assert not outcome.failed
    companies = {c["slug"]: c for c in outcome.summary["companies"]}
    assert companies["ghost"]["status"] == "not_found" and "not found" in companies["ghost"]["error"]
    assert companies["broken"]["status"] == "error" and "503" in companies["broken"]["error"]
    assert companies["careers"]["status"] == "ok" and len(sink.items) == 2
    assert "2 failed" in outcome.status_message


async def test_run_fails_when_no_company_works() -> None:
    router = Router().add(r"boards-api\.greenhouse\.io/v1/boards/ghost/jobs$", 404)
    outcome, sink, _ = await run({"companies": [{"ats": "greenhouse", "slug": "ghost"}]}, router=router)
    assert outcome.failed and sink.items == []
    assert "No company could be scraped" in outcome.status_message


async def test_run_fails_when_input_has_no_usable_board() -> None:
    router = Router().add(r"acme\.example", (200, fixture_bytes("page_no_board.html"), {"content-type": "text/html"}))
    outcome, _, _ = await run({"startUrls": [{"url": "https://acme.example/"}], "companies": [{"ats": "workday", "slug": "x"}]}, router=router)
    assert outcome.failed
    assert "No supported job board" in outcome.status_message
    reasons = [u["reason"] for u in outcome.summary["unresolvedInputs"]]
    assert any("invalid company entry" in r for r in reasons) and any("no supported job board" in r for r in reasons)


async def test_company_website_is_discovered_and_used_as_source() -> None:
    router = add_ats_routes(Router())
    page = fixture_bytes("page_greenhouse_embed.html").replace(b"for=acme", b"for=figma")
    router.add(r"www\.figma-example\.com/careers$", (200, page, {"content-type": "text/html"}))
    outcome, sink, _ = await run({"startUrls": ["https://www.figma-example.com/careers"]}, router=router)
    assert len(sink.items) == 3
    assert {item["sourceUrl"] for item in sink.items} == {"https://www.figma-example.com/careers"}


async def test_duplicate_inputs_are_processed_once() -> None:
    outcome, sink, router = await run({
        "startUrls": [{"url": "https://boards.greenhouse.io/figma"}, {"url": "https://job-boards.greenhouse.io/Figma/jobs/1"}],
        "companies": [{"ats": "greenhouse", "slug": "figma"}],
    })
    assert outcome.summary["duplicateInputsIgnored"] == 2
    assert len(sink.items) == 3
    assert len([u for u in router.urls() if "boards-api.greenhouse.io" in u]) == 1


async def test_start_urls_from_a_linked_text_file() -> None:
    router = add_ats_routes(Router())
    router.add(r"files\.example\.com/boards\.txt$", (200, b"https://boards.greenhouse.io/figma\nhttps://apply.workable.com/careers/\n"))
    outcome, sink, _ = await run({"startUrls": [{"requestsFromUrl": "https://files.example.com/boards.txt"}]}, router=router)
    assert outcome.summary["companiesSucceeded"] == 2 and len(sink.items) == 5


async def test_resumes_after_migration_without_pushing_twice() -> None:
    state = FakeKV({STATE_KEY: {"version": 1, "completed": {"greenhouse:figma": {
        "ats": "greenhouse", "slug": "figma", "status": "ok", "jobsFound": 3, "jobsMatched": 3, "jobsPushed": 3}}}})
    outcome, sink, router = await run({"companies": [{"ats": "greenhouse", "slug": "figma"}, {"ats": "workable", "slug": "careers"}]}, state_kv=state)
    assert {item["ats"] for item in sink.items} == {"workable"}
    assert not any("greenhouse" in u for u in router.urls())
    assert outcome.summary["jobsPushed"] == 5  # 3 restored + 2 new
    assert STATE_KEY not in state.data  # cleaned up when the run finished


async def test_persist_state_records_finished_companies() -> None:
    router = add_ats_routes(Router())
    state = FakeKV()
    async with make_http(router) as http:
        runner = Runner(parse_input({"companies": [{"ats": "workable", "slug": "careers"}]}), http=http, sink=FakeSink(), log=LOG, state_kv=state, now=NOW)
        resolved = await runner.resolve_targets()
        assert [t.key for t in resolved.targets] == ["workable:careers"]
        await runner.run()
        runner._finished = False  # simulate a persist-state event in the middle of a run
        await runner.persist_state()
    assert state.data[STATE_KEY]["completed"]["workable:careers"]["jobsPushed"] == 2


async def test_detail_requests_stop_at_the_charge_limit(monkeypatch) -> None:
    import src.pipeline as pipeline

    monkeypatch.setattr(pipeline, "CHUNK_SIZE", 1)
    outcome, sink, router = await run({"companies": [{"ats": "easycruit", "slug": "kongsberg"}]}, sink=FakeSink(budget=1))
    assert len(sink.items) == 1 and outcome.summary["chargeLimitReached"]
    assert len([u for u in router.urls() if re.search(r"vacancy/\d+\.xml$", u)]) == 1  # no detail fetched for unpaid jobs


async def test_monitoring_state_is_saved_progressively(monkeypatch) -> None:
    import src.pipeline as pipeline

    monkeypatch.setattr(pipeline, "CHUNK_SIZE", 1)
    kv = FakeKV()
    await run({"companies": [{"ats": "greenhouse", "slug": "figma"}], "onlyNewJobs": True}, seen_kv=kv)
    assert kv.writes == 3  # after chunk 1, after chunk 2, final save with chunk 3
    record = next(iter(kv.data.values()))
    assert len(record["seen"]) == 3
