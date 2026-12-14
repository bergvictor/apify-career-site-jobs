"""Nordic ATS added in 1.2 (Varbi, Jobylon, ReachMee).

The adapters are replayed against recorded public responses (tests/fixtures/nordic/<ats>.json, recorded 2026-10-12 from
KTH's Varbi site, LKAB's Jobylon widget and Linköping University's ReachMee site, trimmed to three jobs each; contact
persons, e-mail addresses and phone numbers were replaced by placeholders). Also covered: URL detection, careers-page
sniffing, parsing details, privacy and end-to-end runs through the Runner.
"""

import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
import pytest

from src.ats import ADAPTERS, FetchContext, jobylon, reachmee, varbi
from src.config import parse_input
from src.detect import detect_target, discover_boards, sniff_html, target_from_company
from src.http_client import HttpClient
from src.models import BoardNotFoundError, JobDraft, ScrapeError, Target
from src.runner import Runner
from tests.support import FakeKV, FakeSink

LOG = logging.getLogger("test")
CASSETTES = Path(__file__).parent / "fixtures" / "nordic"
NORDIC_ATS = ["varbi", "reachmee", "jobylon"]
NOW = datetime(2026, 10, 12, 20, 0, tzinfo=UTC)
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
RECORD_KEYS = [
    "id", "atsJobId", "ats", "company", "companySlug", "title", "department", "team", "location", "locations",
    "country", "countries", "workplaceType", "isRemote", "employmentType", "seniority", "postedAt", "updatedAt",
    "jobUrl", "applyUrl", "salary", "description", "sourceUrl", "scrapedAt",
]
VALIDATOR = "c5f766a55eafbb016232008485a24b49"  # Linköping University's public site key (in its embed script)


def _key(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path, urlencode(sorted(parse_qsl(parts.query))), ""))


class Replay:
    """httpx transport answering from recorded exchanges, matched on the full URL including the query string."""

    def __init__(self, *names: str, overrides: dict[str, tuple[int, bytes]] | None = None) -> None:
        self.exchanges: dict[str, dict] = {}
        self.data: dict[str, dict] = {}
        for name in names:
            data = json.loads((CASSETTES / f"{name}.json").read_text(encoding="utf-8"))
            self.data[name] = data
            for exchange in data["exchanges"]:
                self.exchanges[_key(exchange["url"])] = exchange
        self.overrides = {_key(url): response for url, response in (overrides or {}).items()}
        self.requests: list[str] = []
        self.unmatched: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        key = _key(url)
        if key in self.overrides:
            status, body = self.overrides[key]
            return httpx.Response(status, content=body)
        exchange = self.exchanges.get(key)
        if exchange is None:
            self.unmatched.append(url)
            return httpx.Response(599, content=b"no route")
        headers = {"content-type": exchange["content_type"]} if exchange["content_type"] else {}
        return httpx.Response(exchange["status"], content=exchange["body"].encode("utf-8"), headers=headers)

    def http(self, **kwargs) -> HttpClient:
        async def no_sleep(_: float) -> None:
            return None

        kwargs.setdefault("sleep", no_sleep)
        return HttpClient(transport=httpx.MockTransport(self.handler), **kwargs)


async def read_board(adapter, target: Target, http: HttpClient, *, want_description: bool = True, enrich: int = 3) -> list[JobDraft]:
    context = FetchContext(http=http, want_description=want_description, log=LOG)
    drafts: list[JobDraft] = []
    async for page in adapter.iter_pages(target, context):
        drafts.extend(page)
    for draft in drafts[:enrich]:
        await adapter.enrich(draft, target, context)
    return drafts


# --- Recorded boards ---------------------------------------------------------------------------------------------

EXPECTED_FIRST_JOB = {
    "varbi": {
        "native_id": "977491",
        "company_name": "KTH Royal Institute of Technology",
        "location": "Stockholm, Sverige",
        "country_codes": ["SE"],
        "employment_type": "temporary",  # Särskild visstidsanställning, Deltid
        "posted_at": "2026-10-08T22:00:00Z",  # the feed's pubDate (Fri, 09 Oct 2026 00:00:00 +0200)
        "job_url": "https://kth.varbi.com/en/what:job/jobID:977491/",
    },
    "reachmee": {
        "native_id": "29906",
        "company_name": "Linköpings universitet",
        "location": "Linköping",
        "department": "IFM - Institution för fysik, kemi och biologi",
        "employment_type": "full-time",  # Tillsvidareanställning
        "posted_at": None,  # ReachMee career sites publish no posting date
        "job_url": f"https://web103.reachmee.com/ext/I011/853/job?site=6&lang=SE&validator={VALIDATOR}&job_id=29906",
        "apply_url": f"https://web103.reachmee.com/ext/I011/853/apply?site=6&lang=SE&validator={VALIDATOR}&job_id=29906",
    },
    "jobylon": {
        "native_id": "389890",
        "company_name": "LKAB",
        "location": "Kiruna, Sverige",
        "country_codes": ["SE"],
        "workplace_type": "onsite",  # "Arbete på plats"
        "posted_at": "2026-10-12T15:41:30Z",
        "job_url": "https://emp.jobylon.com/jobs/389890-lkab-processingenjor-inom-vatten-till-foradlingen/",
        "apply_url": "https://emp.jobylon.com/applications/jobs/389890/create/",
    },
}


@pytest.mark.parametrize("ats", NORDIC_ATS)
async def test_adapter_replays_recorded_board(ats: str) -> None:
    replay = Replay(ats)
    target = detect_target(replay.data[ats]["board"])
    assert target is not None and target.ats == ats
    async with replay.http() as http:
        drafts = await read_board(ADAPTERS[ats], target, http)
    assert replay.unmatched == [], f"{ats}: requests outside the recording: {replay.unmatched}"
    assert len(drafts) == 3
    for draft in drafts:
        assert draft.native_id and draft.title and draft.company_name
        assert draft.job_url and draft.job_url.startswith("https://")
        assert draft.description_html and draft.description_html.strip(), f"{ats}: missing description"
        assert not draft.pending, f"{ats}: the job page should complete every pending fact"
        assert "Jane Doe" not in json.dumps(draft.__dict__, default=str), f"{ats}: a contact person was read"
    first = drafts[0]
    for field, value in EXPECTED_FIRST_JOB[ats].items():
        assert getattr(first, field) == value, f"{ats}.{field}"


def test_nordic_adapters_are_registered() -> None:
    assert set(NORDIC_ATS) <= set(ADAPTERS)


# --- ReachMee ------------------------------------------------------------------------------------------------------

async def test_reachmee_reads_the_site_key_from_the_embed_script() -> None:
    replay = Replay("reachmee")
    target = Target("reachmee", "I011-853-6", "web103.reachmee.com")
    adapter = reachmee.ReachMeeAdapter()
    async with replay.http() as http:
        drafts = await read_board(adapter, target, http, want_description=False, enrich=0)
    assert len(drafts) == 3
    assert replay.requests[0] == "https://web103.reachmee.com/customerjs/I011-853-6.js"
    assert adapter.board_url(target) == f"https://web103.reachmee.com/ext/I011/853/main?site=6&validator={VALIDATOR}&lang=SE"


async def test_reachmee_uses_the_key_from_the_input_url_without_the_embed_script() -> None:
    replay = Replay("reachmee")
    target = detect_target(f"https://web103.reachmee.com/ext/I011/853/main?site=6&validator={VALIDATOR}&lang=SE")
    async with replay.http() as http:
        await read_board(reachmee.ReachMeeAdapter(), target, http, enrich=0)
    assert not any("customerjs" in url for url in replay.requests)


async def test_reachmee_unknown_site_is_reported_as_not_found() -> None:
    # Unknown sites get an empty embed script (HTTP 200, no key).
    replay = Replay(overrides={"https://web103.reachmee.com/customerjs/I011-999-6.js": (200, b"")})
    async with replay.http() as http:
        with pytest.raises(BoardNotFoundError):
            await read_board(reachmee.ReachMeeAdapter(), Target("reachmee", "I011-999-6", "web103.reachmee.com"), http)


def test_reachmee_site_without_open_jobs() -> None:
    page = (
        "<html><head><title>Sveriges Riksbank | Lediga jobb</title></head><body><main aria-labelledby='joblist-heading'>"
        "<div id='mainjoblist'><p class='text-muted text-center'>Det finns inga lediga tjänster att söka</p></div></main></body></html>"
    )
    assert reachmee.parse_job_list(page, Target("reachmee", "I003-295-19"), "https://web103.reachmee.com/ext/I003/295/main") == []
    with pytest.raises(ScrapeError):
        reachmee.parse_job_list("<html><body>Maintenance</body></html>", Target("reachmee", "I003-295-19"), "https://x.example/")


def test_reachmee_columns_are_read_by_id_whatever_their_header_text() -> None:
    page = (
        "<html><head><title>Göteborgs universitet | Lediga jobb</title></head><body><table id='jobsTable'>"
        "<thead><tr><th id='col-3'>Diarienummer</th><th id='col-1'>Tjänst</th><th id='col-11'>Fakultet</th>"
        "<th id='col-6'>Sista ansökningsdag</th></tr></thead><tbody><tr><td>PAR 2026/677</td>"
        "<td><a href='https://web103.reachmee.com/ext/I005/1035/job?site=6&lang=SE&validator=abc0123456789def&job_id=41397' "
        "class='btn btn-link'>Postdoktor i strukturbiologi</a></td><td>Sahlgrenska akademin</td>"
        "<td><span class='show-mobile'>Sista ansökningsdag:</span><span data-order='1' style='display:none'>2026-11-15</span>"
        " 2026-11-15</td></tr></tbody></table></body></html>"
    )
    [draft] = reachmee.parse_job_list(page, Target("reachmee", "I005-1035-6"), "https://web103.reachmee.com/ext/I005/1035/main")
    assert (draft.native_id, draft.title, draft.company_name) == ("41397", "Postdoktor i strukturbiologi", "Göteborgs universitet")
    assert draft.department == "Sahlgrenska akademin"
    assert draft.location is None and "location" in draft.pending  # no place column: the job page has it
    assert draft.apply_url.endswith("/apply?site=6&lang=SE&validator=abc0123456789def&job_id=41397")


def test_reachmee_job_page_skips_labelled_lines_and_contacts() -> None:
    page = (
        "<main><div class='jobad-header'><h1 id='jobad-heading'>Tekniker</h1></div>"
        "<p class='text-color-muted extid'></p><p class='text-color-muted extid'><span>Diarienummer</span> PAR 2026/1</p>"
        "<div class='jobad-body'><p>Om jobbet</p><div><p>Nested</p></div></div>"
        "<section class='contact'><div class='contact-person'><p class='contact-name'>Jane Doe</p></div></section></main>"
    )
    draft = JobDraft(native_id="1", title="Tekniker", pending={"location"})
    reachmee.apply_job_page(draft, page, include_description=True)
    assert draft.location is None  # the empty place line is not replaced by the reference-number line
    assert draft.description_html == "<p>Om jobbet</p><div><p>Nested</p></div>"
    assert not draft.pending
    with pytest.raises(ScrapeError):  # an unpublished job's page is empty
        reachmee.apply_job_page(JobDraft(native_id="2", title="x"), "<main></main>", include_description=True)


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ("var validator = 'C5F766A55EAFBB016232008485A24B49';\nvar langDef = 'se';", ("c5f766a55eafbb016232008485a24b49", "SE")),
        ("", (None, None)),
    ],
)
def test_reachmee_embed_script_parsing(script: str, expected: tuple) -> None:
    assert reachmee.parse_customer_js(script) == expected


# --- Varbi ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("title", "company"),
    [
        ("Nya lediga jobb hos Stockholms universitet", "Stockholms universitet"),
        ("New jobs at Kustbevakningen", "Kustbevakningen"),
        ("Nya lediga jobb hos KTH Royal Institute of Technology", "KTH Royal Institute of Technology"),
        ("Göteborgs Stad", "Göteborgs Stad"),
        (None, None),
    ],
)
def test_varbi_company_from_feed_title(title: str | None, company: str | None) -> None:
    assert varbi.company_from_channel(title) == company


def test_varbi_job_facts_never_include_contact_rows() -> None:
    page = (
        "<table class='quick-info'><tbody>"
        "<tr class='quick-info-town'><th scope='row'>Ort</th><td>Lund</td></tr>"
        "<tr class='quick-info-contact-list'><th>Kontakt</th><td>Jane Doe, jane.doe@example.com</td></tr>"
        "<tr class='quick-info-union-representative'><th>Facklig företrädare</th><td>John Roe</td></tr>"
        "<tr class='quick-info-country'><th scope='row'>Land</th><td>Sverige</td></tr>"
        "</tbody></table>"
    )
    assert varbi.job_facts(page) == {"town": "Lund", "country": "Sverige"}


async def test_varbi_unknown_site_is_reported_as_not_found() -> None:
    replay = Replay(overrides={"https://nosuchsite.varbi.com/what:rssfeed/": (404, b"Error 404, Page not found.")})
    async with replay.http(max_retries=0) as http:
        with pytest.raises(BoardNotFoundError):
            await read_board(ADAPTERS["varbi"], Target("varbi", "nosuchsite"), http)


async def test_varbi_keeps_the_feed_text_when_no_job_page_is_read() -> None:
    replay = Replay("varbi")
    async with replay.http() as http:
        drafts = await read_board(ADAPTERS["varbi"], Target("varbi", "kth"), http, enrich=0)
    assert all(draft.description_html and draft.description_html.startswith("<p>") for draft in drafts)
    assert all(draft.location is None and draft.pending == {"location"} for draft in drafts)
    assert len(replay.requests) == 1  # just the feed


# --- Jobylon ----------------------------------------------------------------------------------------------------------

def test_jobylon_js_unescape() -> None:
    raw = "\\u003Cp\\u003EMilj\\u00f6\\u002D och h\\u00e5llbarhet\\u003C/p\\u003E \\'quoted\\' \\\\ \\n"
    assert jobylon.js_unescape(raw) == "<p>Miljö- och hållbarhet</p> 'quoted' \\ \n"


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Arbete på plats", "onsite"), ("Hybridarbete", "hybrid"), ("Distansarbete", "remote"), ("Remote", "remote"),
        ("Etätyö", "remote"), ("Op locatie", "onsite"), ("On-site", "onsite"), ("Something else", None), (None, None),
    ],
)
def test_jobylon_workplace_labels(label: str | None, expected: str | None) -> None:
    assert jobylon.workplace_from_label(label) == expected


@pytest.mark.parametrize(
    ("experience", "expected"),
    [("Ingångsnivå", "junior"), ("Lähtötaso", "junior"), ("Entry level", "junior"), ("Senior", "senior"), ("Erfaren", None), (None, None)],
)
def test_jobylon_experience_as_seniority_hint(experience: str | None, expected: str | None) -> None:
    assert jobylon.seniority_hint(experience) == expected


def test_jobylon_company_name() -> None:
    assert jobylon.company_name_from_page('<meta property="og:site_name" content="Jobylon" /><meta property="og:title" content="LKAB" />') == "LKAB"
    assert jobylon.company_name_from_page("<title>\n  Söderberg &amp; Partners\n | Jobylon</title>") == "Söderberg & Partners"
    assert jobylon.company_name_from_page("<title>Jobylon</title>") is None


def test_jobylon_widget_without_job_list_fails_loudly() -> None:
    with pytest.raises(ScrapeError):
        jobylon.parse_widget("alert('Jobs could not be loaded')", Target("jobylon", "1"))
    assert jobylon.parse_widget("var html_embed = '<div class=\"jobylon-job-list\"></div>';", Target("jobylon", "1")) == []


async def test_jobylon_unknown_company_is_reported_as_not_found() -> None:
    url = "https://cdn.jobylon.com/jobs/companies/99999999/embed/v1/?target=jobylon-jobs-widget&page_size=100"
    replay = Replay(overrides={url: (404, b"<html>Not found</html>")})
    async with replay.http(max_retries=0) as http:
        with pytest.raises(BoardNotFoundError):
            await read_board(ADAPTERS["jobylon"], Target("jobylon", "99999999"), http)


# --- Detection ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("url", "ats", "slug", "region"),
    [
        ("https://kth.varbi.com/what:rssfeed/", "varbi", "kth", None),
        ("https://su.varbi.com/en/what:job/jobID:977425/", "varbi", "su", None),
        ("https://migrationsverket.varbi.com/se/apply/positionquick/958253/?where=4", "varbi", "migrationsverket", None),
        ("https://uu.varbi.com/se/what:subscribe/type:checklist/", "varbi", "uu", None),
        (f"https://web103.reachmee.com/ext/I011/853/main?site=6&validator={VALIDATOR}&lang=SE", "reachmee", "I011-853-6", "web103.reachmee.com"),
        ("https://web103.reachmee.com/ext/I005/1035/job?site=6&lang=SE&validator=3038fcf1516ea1184a6da70a891f87da&job_id=41397",
         "reachmee", "I005-1035-6", "web103.reachmee.com"),
        ("https://web103.reachmee.com/ext/i003/295/main?site=19&validator=1a17bae67632d75e6460e201ea6f3a91", "reachmee", "I003-295-19",
         "web103.reachmee.com"),
        ("https://web103.reachmee.com/customerjs/I021-1746-6.js", "reachmee", "I021-1746-6", "web103.reachmee.com"),
        ("https://cdn.jobylon.com/jobs/companies/671/embed/v3/?show_filters=1", "jobylon", "671", None),
        ("https://cdn.jobylon.com/jobs/companies/3142/embed/v1/?target=jobylon-jobs-widget", "jobylon", "3142", None),
        ("https://emp.jobylon.com/companies/3142-lkab/", "jobylon", "3142", None),
        ("https://emp.jobylon.com/companies/953/", "jobylon", "953", None),
    ],
)
def test_detects_nordic_boards(url: str, ats: str, slug: str, region: str | None) -> None:
    target = detect_target(url)
    assert target is not None, url
    assert (target.ats, target.slug, target.region) == (ats, slug, region)


@pytest.mark.parametrize(
    "url",
    [
        "https://cdn.varbi.com/1218/2acbd5e32bb65d64db3707ef0043ab52.jpg",  # Varbi's image CDN
        "https://www.varbi.com/",
        "https://login.varbi.com/",
        "https://site106.reachmee.com/Public/rssfeed/external.ashx?id=5&InstallationID=I003&CustomerName=oru&lang=SE",  # robots: Disallow
        "https://web103.reachmee.com/ext/I021/1746/main",  # no site number
        "https://www.reachmee.com/",
        "https://emp.jobylon.com/jobs/389618-lkab-produktionschef-till-lastning-och-bergtransport/",  # a job page: company unknown
        "https://media-eu.jobylon.com/assets_media/companies/3142/lkab-logo-jbl.157d7cfa.png",
        "https://feed.jobylon.com/feeds/abc123/",
        "https://www.jobylon.com/",
    ],
)
def test_ignores_nordic_non_board_urls(url: str) -> None:
    assert detect_target(url) is None


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        ({"ats": "varbi", "slug": "KTH"}, ("varbi", "kth", None, None)),
        ({"ats": "varbi", "slug": "kth.varbi.com"}, ("varbi", "kth", None, None)),
        ({"ats": "jobylon", "slug": "3142", "name": "LKAB"}, ("jobylon", "3142", None, "LKAB")),
        ({"ats": "reachmee", "slug": "i011-853-6"}, ("reachmee", "I011-853-6", "web103.reachmee.com", None)),
        ({"ats": "ReachMee", "slug": f"https://web103.reachmee.com/ext/I011/853/main?site=6&validator={VALIDATOR}"},
         ("reachmee", "I011-853-6", "web103.reachmee.com", None)),
    ],
)
def test_nordic_company_entries(entry: dict, expected: tuple) -> None:
    target = target_from_company(entry)
    assert target is not None
    assert (target.ats, target.slug, target.region, target.name) == expected


@pytest.mark.parametrize(
    "entry",
    [{"ats": "jobylon", "slug": "lkab"}, {"ats": "reachmee", "slug": "853"}, {"ats": "varbi", "slug": "www"}, {"ats": "varbi", "slug": "a b"}],
)
def test_invalid_nordic_company_entries(entry: dict) -> None:
    assert target_from_company(entry) is None


# --- Careers-page sniffing ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("page", "expected"),
    [
        ('<div id="rm_container"></div><script src="https://web103.reachmee.com/customerjs/I021-1746-6.js"></script>', ["reachmee/I021-1746-6"]),
        ('<a href="https://web103.reachmee.com/ext/I005/1035/subscribe?site=6&amp;validator=3038fcf1516ea1184a6da70a891f87da&amp;lang=SE">'
         "Prenumerera</a>", ["reachmee/I005-1035-6"]),
        ('<div id="jobylon-jobs-widget"></div><script>var jbl_company_id = 3142; var jbl_version = "v1";</script>'
         '<script src="https://cdn.jobylon.com/embedder.js"></script>', ["jobylon/3142"]),
        ('<iframe src="https://cdn.jobylon.com/jobs/companies/671/embed/v3/?show_filters=1"></iframe>', ["jobylon/671"]),
        ('<a href="https://uu.varbi.com/se/what:subscribe/type:checklist/">Bevaka</a>', ["varbi/uu"]),
        ('<img src="https://cdn.varbi.com/666/logo.png"><img src="https://media-eu.jobylon.com/assets_media/companies/3142/x.png">', []),
    ],
)
def test_sniffs_nordic_boards(page: str, expected: list[str]) -> None:
    assert [t.label for t in sniff_html(page, "https://www.example.se/jobba-hos-oss")] == expected


def test_jobylon_job_page_names_its_company_only_on_jobylon() -> None:
    page = Replay("jobylon").exchanges[_key("https://emp.jobylon.com/jobs/389890-lkab-processingenjor-inom-vatten-till-foradlingen/")]["body"]
    assert [t.label for t in sniff_html(page, "https://emp.jobylon.com/jobs/389890-lkab-processingenjor-inom-vatten-till-foradlingen/")] == ["jobylon/3142"]
    assert sniff_html(page, "https://www.example.com/copied-page") == []  # the tracking snippet alone proves nothing elsewhere


async def test_discover_follows_a_jobylon_job_link_to_find_the_company() -> None:
    careers = (
        b'<html><body><h1>Lediga tj\xc3\xa4nster</h1><ul><li><a href="https://emp.jobylon.com/jobs/'
        b'389890-lkab-processingenjor-inom-vatten-till-foradlingen/">Processingenj\xc3\xb6r</a></li></ul></body></html>'
    )
    replay = Replay("jobylon", overrides={"https://www.example.se/karriar/lediga-tjanster/": (200, careers)})
    async with replay.http() as http:
        result = await discover_boards("https://www.example.se/karriar/lediga-tjanster/", http)
    assert [t.label for t in result.targets] == ["jobylon/3142"]
    assert result.targets[0].source_url == "https://www.example.se/karriar/lediga-tjanster/"
    assert result.pages_fetched == 2


# --- End to end through the Runner -----------------------------------------------------------------------------------------

NORDIC_COMPANIES = [
    {"ats": "varbi", "slug": "kth"},
    {"ats": "reachmee", "slug": "I011-853-6"},
    {"ats": "jobylon", "slug": "3142"},
]


async def run(raw_input: dict, *, sink: FakeSink | None = None, seen_kv=None):
    replay = Replay(*NORDIC_ATS)
    sink = sink or FakeSink()
    async with replay.http() as http:
        runner = Runner(parse_input(raw_input), http=http, sink=sink, log=LOG, seen_kv=seen_kv, now=NOW)
        outcome = await runner.run()
    return outcome, sink, replay


async def test_nordic_boards_end_to_end() -> None:
    outcome, sink, replay = await run({"companies": NORDIC_COMPANIES})
    assert not outcome.failed and replay.unmatched == []
    assert outcome.summary["companiesSucceeded"] == 3
    assert outcome.summary["jobsPushed"] == len(sink.items) == 9
    ids = {item["id"] for item in sink.items}
    assert {"varbi:kth:977491", "reachmee:i011-853-6:29906", "jobylon:3142:389890"} <= ids
    for item in sink.items:
        assert list(item) == RECORD_KEYS
        assert item["title"] and item["company"] and item["jobUrl"].startswith("https://")
        assert item["description"] and "<" not in item["description"]
        assert item["postedAt"] is None or ISO.match(item["postedAt"])
        assert item["sourceUrl"].startswith("https://")
    by_ats = {item["ats"]: item for item in sink.items if item["atsJobId"] in ("977491", "29906", "389890")}
    assert (by_ats["varbi"]["country"], by_ats["jobylon"]["country"], by_ats["reachmee"]["country"]) == ("SE", "SE", "SE")
    assert by_ats["jobylon"]["workplaceType"] == "onsite"
    assert by_ats["reachmee"]["postedAt"] is None
    # ReachMee's board URL carries the site key learned from the embed script, so the source link opens.
    assert f"validator={VALIDATOR}" in by_ats["reachmee"]["sourceUrl"]


async def test_nordic_contacts_never_reach_the_output() -> None:
    _, sink, _ = await run({"companies": NORDIC_COMPANIES, "descriptionFormat": "both"})
    dump = json.dumps(sink.items, ensure_ascii=False)
    for secret in ("Jane Doe", "jane.doe@example.com", "contact@example.com", "+46 70 000 00 00", "+46 13 000 00 00"):
        assert secret not in dump, secret


async def test_location_filter_reads_varbi_job_pages_before_deciding() -> None:
    outcome, sink, replay = await run({"companies": [NORDIC_COMPANIES[0]], "locations": ["Sverige"], "descriptionFormat": "none"})
    assert len(sink.items) == 3 and all(item["country"] == "SE" for item in sink.items)
    assert sum("what:job" in url for url in replay.requests) == 3  # one job page per job, needed for the place
    outcome, sink, _ = await run({"companies": [NORDIC_COMPANIES[0]], "locations": ["Oslo"], "descriptionFormat": "none"})
    assert sink.items == [] and outcome.summary["jobsMatched"] == 0


async def test_remote_filter_checks_jobylon_workplace_on_the_job_page() -> None:
    _, sink, replay = await run({"companies": [NORDIC_COMPANIES[2]], "remoteOnly": True, "descriptionFormat": "none"})
    assert sink.items == []  # all three LKAB jobs are on-site
    assert sum("emp.jobylon.com/jobs/" in url for url in replay.requests) == 3


async def test_reachmee_jobs_have_no_date_so_a_date_filter_drops_them() -> None:
    _, sink, _ = await run({"companies": [NORDIC_COMPANIES[1]], "postedWithinDays": 30})
    assert sink.items == []


async def test_nordic_monitoring_and_charge_limit() -> None:
    kv = FakeKV()
    _, first, _ = await run({"companies": NORDIC_COMPANIES, "onlyNewJobs": True, "monitoringId": "nordic"}, seen_kv=kv)
    assert len(first.items) == 9
    outcome, second, _ = await run({"companies": NORDIC_COMPANIES, "onlyNewJobs": True, "monitoringId": "nordic"}, seen_kv=kv)
    assert second.items == [] and outcome.summary["jobsAlreadySeen"] == 9
    outcome, limited, _ = await run({"companies": NORDIC_COMPANIES}, sink=FakeSink(budget=4))
    assert len(limited.items) == 4 and outcome.summary["chargeLimitReached"] is True
