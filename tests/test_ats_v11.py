"""v1.1 ATS (Workday, BambooHR, Breezy, Pinpoint, Rippling, JazzHR, Gem): adapters replayed against recorded,
trimmed public responses (tests/fixtures/v11/<ats>.json, recorded 2026-10-12 from real boards), URL detection,
detail-request pacing, the JazzHR description fallback and the Workday company-name fallback."""

import asyncio
import json
import logging
import re
from pathlib import Path

import pytest

from src.ats import ADAPTERS, FetchContext, jazzhr, workday
from src.ats.base import AtsAdapter
from src.detect import detect_target
from src.models import JobDraft, ScrapeError, Target
from src.pipeline import _enrich_all
from tests.support import Router, make_http

LOG = logging.getLogger("test")
CASSETTES = Path(__file__).parent / "fixtures" / "v11"
V11_ATS = ["workday", "bamboohr", "breezy", "pinpoint", "rippling", "jazzhr", "gem"]


def load_cassette(ats: str) -> tuple[dict, Router]:
    data = json.loads((CASSETTES / f"{ats}.json").read_text(encoding="utf-8"))
    by_url: dict[str, list] = {}
    for exchange in data["exchanges"]:
        body = exchange["body"].encode("utf-8")
        headers = {"content-type": exchange["content_type"]} if exchange["content_type"] else {}
        by_url.setdefault(exchange["url"], []).append((exchange["status"], body, headers))
    router = Router()
    for url, responses in by_url.items():
        router.add("^" + re.escape(url) + "$", *responses)
    return data, router


@pytest.mark.parametrize("ats", V11_ATS)
async def test_adapter_replays_recorded_board(ats: str) -> None:
    data, router = load_cassette(ats)
    target = detect_target(data["board"])
    assert target is not None and target.ats == ats
    adapter = ADAPTERS[ats]
    async with make_http(router) as http:
        context = FetchContext(http=http, want_description=True, log=LOG, max_jobs=3)
        drafts: list[JobDraft] = []
        async for page in adapter.iter_pages(target, context):
            drafts.extend(page)
            if len(drafts) >= 3:
                break
        drafts = drafts[:3]
        if adapter.needs_detail:
            for draft in drafts:
                await adapter.enrich(draft, target, context)
    assert drafts, f"{ats}: no jobs parsed from the recorded board"
    assert router.unmatched == [], f"{ats}: requests outside the recording: {router.unmatched}"
    for draft in drafts:
        assert draft.native_id and draft.title, ats
        assert draft.job_url and draft.job_url.startswith("https://"), ats
        assert draft.company_name, ats
        assert draft.description_html and draft.description_html.strip(), f"{ats}: missing description"


def test_v11_adapters_are_registered() -> None:
    assert set(V11_ATS) <= set(ADAPTERS)


@pytest.mark.parametrize(
    ("url", "ats", "slug"),
    [
        ("https://adobe.wd5.myworkdayjobs.com/external_experienced", "workday", "adobe/external_experienced"),
        ("https://gevernova.wd5.myworkdayjobs.com/en-US/Vernova_ExternalSite", "workday", "gevernova/Vernova_ExternalSite"),
        ("https://nvidia.wd5.myworkdayjobs.com/nvidiaexternalcareersite/job/US-CA-Santa-Clara/Engineer_JR123", "workday",
         "nvidia/nvidiaexternalcareersite"),
        ("https://vespaai.bamboohr.com/careers", "bamboohr", "vespaai"),
        ("https://leaddesk.breezy.hr/", "breezy", "leaddesk"),
        ("https://aria.pinpointhq.com/", "pinpoint", "aria"),
        ("https://ats.rippling.com/sanas/jobs", "rippling", "sanas"),
        ("https://snapsheet.applytojob.com/apply", "jazzhr", "snapsheet"),
        ("https://jobs.gem.com/gem", "gem", "gem"),
    ],
)
def test_detects_v11_boards(url: str, ats: str, slug: str) -> None:
    target = detect_target(url)
    assert target is not None
    assert (target.ats, target.slug) == (ats, slug)


class _SlowAdapter(AtsAdapter):
    name = "slow"
    needs_detail = True
    detail_concurrency = 2

    def __init__(self) -> None:
        self.active = 0
        self.peak = 0

    async def enrich(self, draft: JobDraft, target: Target, ctx: FetchContext) -> None:
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(0.01)
        self.active -= 1


async def test_detail_requests_respect_the_adapter_cap() -> None:
    adapter = _SlowAdapter()
    drafts = [JobDraft(native_id=str(i), title=f"Job {i}") for i in range(8)]
    errors = await _enrich_all(adapter, drafts, Target("slow", "x"), None)  # type: ignore[arg-type]
    assert errors == 0
    assert adapter.peak == 2


def test_jazzhr_uses_the_page_description_without_jobposting_data() -> None:
    page = (
        '<html><script type="application/ld+json">{"@type": "Organization", "name": "Acme"}</script>'
        '<div id="job-description"><p>Build things.</p><div class="inner"><ul><li>Python</li></ul></div></div>'
        '<div id="footer">x</div></html>'
    )
    draft = JobDraft(native_id="abc12345", title="Engineer", pending={"date"})
    jazzhr.apply_job_page(draft, page, include_description=True)
    assert draft.description_html == '<p>Build things.</p><div class="inner"><ul><li>Python</li></ul></div>'
    assert not draft.pending


def test_jazzhr_without_any_description_still_fails_loudly() -> None:
    with pytest.raises(ScrapeError):
        jazzhr.apply_job_page(JobDraft(native_id="abc12345", title="Engineer"), "<html><body>nothing</body></html>",
                              include_description=True)


@pytest.mark.parametrize(
    ("tenant", "expected"),
    [("adobe", "Adobe"), ("ge-healthcare", "Ge Healthcare"), ("NVIDIA", "NVIDIA"), ("my_company", "My Company")],
)
def test_workday_tenant_display_name(tenant: str, expected: str) -> None:
    assert workday.tenant_display_name(tenant) == expected


def test_schemas_list_every_supported_ats() -> None:
    """Apify validates every pushed item against the dataset schema: an ATS missing from its enum makes every
    job of that ATS fail on the platform (2026-10-12: 'Schema validation failed' for all 7 new ATS)."""
    root = Path(__file__).resolve().parent.parent / ".actor"
    dataset = json.loads((root / "dataset_schema.json").read_text(encoding="utf-8"))
    inputs = json.loads((root / "input_schema.json").read_text(encoding="utf-8"))
    assert set(ADAPTERS) <= set(dataset["fields"]["properties"]["ats"]["enum"])
    assert set(ADAPTERS) <= set(inputs["properties"]["companies"]["items"]["properties"]["ats"]["enum"])
