"""Live smoke tests against real public job boards - one per ATS.

Skipped by default (see pytest.ini). Run before a release with:  pytest -m live
Each test makes 1-3 light GET requests to an official public endpoint. Boards can legitimately change,
so a failure means "check this board", not necessarily a bug.
"""

import logging

import pytest

from src.ats import ADAPTERS, FetchContext
from src.http_client import HttpClient
from src.models import Target
from src.pipeline import prepare_draft

pytestmark = pytest.mark.live
LOG = logging.getLogger("live")

BOARDS = [
    Target("greenhouse", "greenhouse"),
    Target("lever", "lever", "eu"),
    Target("ashby", "ashby"),
    Target("smartrecruiters", "BoschGroup"),
    Target("recruitee", "o2h"),
    Target("workable", "careers"),
    Target("personio", "junglueck", "de"),
    Target("teamtailor", "career"),
    Target("easycruit", "kongsberg"),
    Target("varbi", "kth"),  # KTH Royal Institute of Technology
    Target("jobylon", "3142"),  # LKAB
    Target("reachmee", "I011-853-6", "web103.reachmee.com"),  # Linköping University
]
NO_POSTING_DATE = {"reachmee"}  # ReachMee career sites publish no posting date


@pytest.mark.parametrize("target", BOARDS, ids=lambda t: t.ats)
async def test_live_board(target: Target) -> None:
    adapter = ADAPTERS[target.ats]
    async with HttpClient(max_concurrency=2) as http:
        ctx = FetchContext(http=http, want_description=True, log=LOG)
        drafts = []
        async for page in adapter.iter_pages(target, ctx):
            drafts.extend(page)
            break  # first page is enough for a smoke test
        assert drafts, f"{target.label}: no jobs returned - the board may have changed"
        first = prepare_draft(drafts[0])
        if adapter.needs_detail:
            await adapter.enrich(first, target, ctx)
    assert first.title and first.native_id
    assert first.job_url and first.job_url.startswith("https://")
    assert first.posted_at or first.updated_at or target.ats in NO_POSTING_DATE
    assert first.description_html, f"{target.label}: description missing"
