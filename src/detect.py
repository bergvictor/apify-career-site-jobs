"""Detect the ATS and board identifier from URLs, and find boards embedded in company career pages."""

from __future__ import annotations

import html
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

from .http_client import HttpClient, HttpError, NotFoundError
from .models import SUPPORTED_ATS, Target

_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
_SUBDOMAIN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_ASHBY_NAME = re.compile(r"^[^/?#]{1,100}$")

_GREENHOUSE_BOARD_HOSTS = {
    "boards.greenhouse.io", "job-boards.greenhouse.io", "job-boards.eu.greenhouse.io", "boards.eu.greenhouse.io",
    "app.greenhouse.io",
}
_GREENHOUSE_API_HOSTS = {"boards-api.greenhouse.io", "boards-api.eu.greenhouse.io", "api.greenhouse.io"}
_RESERVED_SUBDOMAINS = {
    "recruitee": {"www", "app", "api", "blog", "support", "help", "cdn", "status", "docs", "partners", "careers-api"},
    "workable": {"www", "apply", "jobs", "help", "resources", "api", "status", "blog", "careers", "engineering", "app"},
    "personio": {"www", "api"},
    "teamtailor": {"www", "app", "api", "support", "help", "blog", "status", "docs", "assets", "partner", "partners", "api-docs", "demo"},
    "easycruit": {"www", "api", "help", "cdn", "admin", "candidate", "static"},
    "bamboohr": {
        "www", "api", "app", "help", "status", "partners", "marketplace", "developers", "docs", "login", "blog", "resources",
        "community", "support", "cdn", "static", "staticfe", "info", "go", "learn", "security", "trust", "careers",
    },
    "breezy": {"www", "app", "api", "help", "support", "developer", "developers", "blog", "status", "assets", "attachments", "cdn", "static", "marketing", "partners", "info"},
    "pinpoint": {"www", "app", "api", "help", "support", "status", "developers", "docs", "blog", "cdn", "assets", "static", "marketplace", "info", "trust"},
    "jazzhr": {"www", "app", "api", "help", "static", "cdn", "assets"},
    "varbi": {
        "www", "cdn", "login", "api", "static", "assets", "media", "img", "images", "files", "help", "support", "status",
        "docs", "blog", "admin", "app", "mail", "dev", "test", "demo", "beta",
    },
}
# ReachMee career sites: https://web103.reachmee.com/ext/I011/853/main?site=6&validator=... and the customer's embed
# script /customerjs/I011-853-6.js. The RSS host (site106.reachmee.com) disallows all robots and is not used.
_REACHMEE_HOST = re.compile(r"^web\d{1,4}\.reachmee\.com$")
_REACHMEE_INSTALLATION = re.compile(r"^I\d{3}$", re.IGNORECASE)
_REACHMEE_SCRIPT = re.compile(r"^(I\d{3})-(\d{1,7})-(\d{1,4})\.js$", re.IGNORECASE)
_REACHMEE_SLUG = re.compile(r"^(I\d{3})-(\d{1,7})-(\d{1,4})$", re.IGNORECASE)
_REACHMEE_DEFAULT_HOST = "web103.reachmee.com"
# Jobylon company ids: cdn.jobylon.com/jobs/companies/3142/embed/..., emp.jobylon.com/companies/3142-lkab/
_JOBYLON_COMPANY = re.compile(r"^(\d{1,9})(?:-[\w-]*)?$")
_WORKABLE_RESERVED_PATHS = {"api", "j", "assets", "static", "oauth", "signin", "login", "careers-page", "embed"}
_SMARTRECRUITERS_RESERVED_PATHS = {"oneclick-ui", "external-referrals", "sr-jobs", "api", "ui", "company", "job-widget", "assets", "static"}
_RIPPLING_RESERVED_PATHS = {"api", "_next", "static", "assets", "embed", "favicon.ico", "robots.txt", "sitemap.xml"}
_GEM_RESERVED_PATHS = {"api", "_next", "static", "assets", "embed", "favicon.ico", "robots.txt", "sitemap.xml"}
_WORKDAY_JOBS_HOST = re.compile(r"^([a-z0-9][a-z0-9-]*)\.wd\d{1,3}\.myworkdayjobs\.com$")
_WORKDAY_SITE_HOST = re.compile(r"^wd\d{1,3}\.myworkdaysite\.com$")
_WORKDAY_SHORTHAND = re.compile(r"^([a-z0-9][a-z0-9-]*)\.(wd\d{1,3})/([A-Za-z0-9][A-Za-z0-9_.-]{0,99})/?$", re.IGNORECASE)
_WORKDAY_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
_WORKDAY_RESERVED_PATHS = {"wday", "job", "jobs", "login", "apply", "recruiting", "assets", "details", "userhome"}
_LOCALE = re.compile(r"^[a-z]{2}-(?:[A-Za-z]{2}|\d{3})$")  # en-US, de-DE, es-419
_ATS_ALIASES = {"breezyhr": "breezy", "jazz": "jazzhr", "pinpointhq": "pinpoint", "bamboo": "bamboohr", "myworkdayjobs": "workday"}


def normalize_url(url: str | None) -> str | None:
    """Add a scheme when missing and reject anything that is not an http(s) URL with a host."""
    if not url or not isinstance(url, str):
        return None
    url = html.unescape(url.strip())
    if not url:
        return None
    if url.startswith("//"):
        url = "https:" + url
    elif not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        url = "https://" + url.lstrip("/")
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname or "." not in parts.hostname:
        return None
    return url


def _sub(host: str, domain: str) -> str | None:
    """'acme' for host 'acme.recruitee.com' and domain 'recruitee.com'."""
    suffix = "." + domain
    if not host.endswith(suffix):
        return None
    sub = host[: -len(suffix)]
    return sub if _SUBDOMAIN.match(sub) else None


def detect_target(url: str | None) -> Target | None:
    """Return the board for a URL on a supported ATS domain, or None (e.g. a company's own website)."""
    normalized = normalize_url(url)
    if not normalized:
        return None
    parts = urlsplit(normalized)
    host = (parts.hostname or "").lower().rstrip(".")
    segments = [unquote(s) for s in parts.path.split("/") if s]
    query = parse_qs(parts.query)
    first = segments[0] if segments else None

    def make(ats: str, slug: str | None, region: str | None = None) -> Target | None:
        if not slug:
            return None
        slug = slug.strip()
        if ats == "ashby":
            return Target(ats, slug, region, normalized) if _ASHBY_NAME.match(slug) else None
        return Target(ats, slug, region, normalized) if _SLUG.match(slug) else None

    def workday(tenant: str | None, site: str | None) -> Target | None:
        if not tenant or not site or not _WORKDAY_NAME.match(tenant) or not _WORKDAY_NAME.match(site):
            return None
        if site.lower() in _WORKDAY_RESERVED_PATHS:
            return None
        return Target("workday", f"{tenant}/{site}", host, normalized)

    # Workday ---------------------------------------------------------------------------
    if (match := _WORKDAY_JOBS_HOST.match(host)) or _WORKDAY_SITE_HOST.match(host):
        rest = segments[1:] if segments and _LOCALE.match(segments[0]) else segments
        if len(rest) >= 4 and rest[0] == "wday" and rest[1] == "cxs":  # the API itself
            return workday(rest[2], rest[3])
        if match:  # https://{tenant}.wd5.myworkdayjobs.com/[en-US/]{site}/job/...
            return workday(match.group(1), rest[0] if rest else None)
        if len(rest) >= 3 and rest[0] == "recruiting":  # https://wd5.myworkdaysite.com/[en-US/]recruiting/{tenant}/{site}
            return workday(rest[1], rest[2])
        return None

    # Greenhouse ------------------------------------------------------------------
    if host == "greenhouse.io" or host.endswith(".greenhouse.io"):
        if "for" in query:
            return make("greenhouse", query["for"][0])
        if host in _GREENHOUSE_API_HOSTS and len(segments) >= 3 and segments[0] == "v1" and segments[1] == "boards":
            return make("greenhouse", segments[2])
        if host in _GREENHOUSE_BOARD_HOSTS and first and first not in ("embed", "v1"):
            return make("greenhouse", first)
        return None

    # Lever -------------------------------------------------------------------------
    if host in ("jobs.lever.co", "jobs.eu.lever.co"):
        return make("lever", first, "eu" if ".eu." in host else None)
    if host in ("api.lever.co", "api.eu.lever.co"):
        if len(segments) >= 3 and segments[0] == "v0" and segments[1] == "postings":
            return make("lever", segments[2], "eu" if ".eu." in host else None)
        return None

    # Ashby -------------------------------------------------------------------------
    if host == "jobs.ashbyhq.com":
        return make("ashby", first) if first and first not in ("api", "embed") else None
    if host == "api.ashbyhq.com":
        if len(segments) >= 3 and segments[0] == "posting-api" and segments[1] == "job-board":
            return make("ashby", segments[2])
        return None

    # SmartRecruiters ------------------------------------------------------------------
    if host in ("careers.smartrecruiters.com", "jobs.smartrecruiters.com"):
        if first and first.lower() not in _SMARTRECRUITERS_RESERVED_PATHS:
            return make("smartrecruiters", first)
        return None
    if host == "api.smartrecruiters.com":
        if len(segments) >= 3 and segments[0] == "v1" and segments[1] == "companies":
            return make("smartrecruiters", segments[2])
        return None

    # Recruitee -------------------------------------------------------------------------
    if sub := _sub(host, "recruitee.com"):
        return make("recruitee", sub) if sub not in _RESERVED_SUBDOMAINS["recruitee"] else None

    # Workable --------------------------------------------------------------------------
    if host == "apply.workable.com":
        if len(segments) >= 5 and segments[:4] == ["api", "v1", "widget", "accounts"]:
            return make("workable", segments[4])
        if len(segments) >= 4 and segments[0] == "api" and segments[2] == "accounts":
            return make("workable", segments[3])
        if first and first not in _WORKABLE_RESERVED_PATHS:
            return make("workable", first)
        return None
    if host == "www.workable.com" and len(segments) >= 3 and segments[0] == "api" and segments[1] == "accounts":
        return make("workable", segments[2])
    if sub := _sub(host, "workable.com"):
        return make("workable", sub) if sub not in _RESERVED_SUBDOMAINS["workable"] else None

    # Personio --------------------------------------------------------------------------
    for tld in ("de", "com"):
        if sub := _sub(host, f"jobs.personio.{tld}"):
            return make("personio", sub, tld) if sub not in _RESERVED_SUBDOMAINS["personio"] else None

    # Teamtailor ------------------------------------------------------------------------
    if sub := _sub(host, "na.teamtailor.com"):
        return make("teamtailor", host) if sub not in _RESERVED_SUBDOMAINS["teamtailor"] else None
    if sub := _sub(host, "teamtailor.com"):
        return make("teamtailor", sub) if sub not in _RESERVED_SUBDOMAINS["teamtailor"] else None

    # EasyCruit -------------------------------------------------------------------------
    if sub := _sub(host, "easycruit.com"):
        return make("easycruit", sub) if sub not in _RESERVED_SUBDOMAINS["easycruit"] else None

    # Varbi -------------------------------------------------------------------------------
    if sub := _sub(host, "varbi.com"):
        return make("varbi", sub) if sub not in _RESERVED_SUBDOMAINS["varbi"] else None

    # ReachMee -----------------------------------------------------------------------------
    if _REACHMEE_HOST.match(host):
        if len(segments) >= 3 and segments[0].lower() == "ext" and _REACHMEE_INSTALLATION.match(segments[1]):
            site = (query.get("site") or [""])[0]
            if segments[2].isdigit() and len(segments[2]) <= 7 and site.isdigit() and len(site) <= 4:
                return make("reachmee", f"{segments[1].upper()}-{segments[2]}-{site}", host)
            return None
        if len(segments) == 2 and segments[0].lower() == "customerjs" and (script := _REACHMEE_SCRIPT.match(segments[1])):
            return make("reachmee", f"{script.group(1).upper()}-{script.group(2)}-{script.group(3)}", host)
        return None

    # Jobylon ------------------------------------------------------------------------------
    if host == "cdn.jobylon.com":
        if len(segments) >= 3 and segments[:2] == ["jobs", "companies"] and segments[2].isdigit() and len(segments[2]) <= 9:
            return make("jobylon", segments[2])
        return None
    if host == "emp.jobylon.com":  # company pages; a job page names its company only in the page itself
        if len(segments) >= 2 and segments[0] == "companies" and (company := _JOBYLON_COMPANY.match(segments[1])):
            return make("jobylon", company.group(1))
        return None

    # BambooHR, Breezy HR, Pinpoint, JazzHR (company subdomains) ---------------------------
    for ats, domain in (("bamboohr", "bamboohr.com"), ("breezy", "breezy.hr"), ("pinpoint", "pinpointhq.com"), ("jazzhr", "applytojob.com")):
        if sub := _sub(host, domain):
            return make(ats, sub) if sub not in _RESERVED_SUBDOMAINS[ats] else None
    if host in ("app.jazz.co", "app.jazzhr.com"):  # career widget: /widgets/basic/create/{company}
        if len(segments) >= 4 and segments[0] == "widgets" and segments[2] == "create":
            return make("jazzhr", segments[3].lower())
        return None

    # Rippling ------------------------------------------------------------------------------
    if host == "ats.rippling.com":
        rest = segments[1:] if segments and _LOCALE.match(segments[0]) else segments
        board = rest[0] if rest else None
        return make("rippling", board) if board and board.lower() not in _RIPPLING_RESERVED_PATHS else None
    if host == "api.rippling.com":
        if len(segments) >= 6 and segments[:5] == ["platform", "api", "ats", "v1", "board"]:
            return make("rippling", segments[5])
        return None

    # Gem -----------------------------------------------------------------------------------
    if host == "jobs.gem.com":
        return make("gem", first) if first and first.lower() not in _GEM_RESERVED_PATHS else None
    if host == "api.gem.com":
        if len(segments) >= 3 and segments[0] == "job_board":
            return make("gem", segments[2])
        return None

    return None


def target_from_company(entry: dict) -> Target | None:
    """Build a target from a ``companies`` input item: {"ats": "greenhouse", "slug": "figma", "name": "Figma"}."""
    if not isinstance(entry, dict):
        return None
    ats = str(entry.get("ats") or "").strip().lower().replace(" ", "")
    ats = _ATS_ALIASES.get(ats, ats)
    slug = str(entry.get("slug") or "").strip()
    name = (str(entry.get("name")).strip() or None) if entry.get("name") else None
    if not slug:
        return None
    if ats == "workday" and (shorthand := _WORKDAY_SHORTHAND.match(slug)):  # "acme.wd5/External"
        tenant, wd, site = shorthand.groups()
        slug = f"https://{tenant.lower()}.{wd.lower()}.myworkdayjobs.com/{site}"
    detected = detect_target(slug) if "." in slug else None  # a board URL or host pasted into "slug"
    if detected and (not ats or detected.ats == ats.split("-")[0]):
        return replace(detected, name=name)
    if detected or slug.lower().startswith(("http://", "https://")) or ("/" in slug and "." in slug):
        return None
    region = None
    if ats in ("lever-eu", "lever_eu"):
        ats, region = "lever", "eu"
    elif ats in ("greenhouse-eu", "greenhouse_eu"):
        ats = "greenhouse"
    elif ats in ("personio-com", "personio_com"):
        ats, region = "personio", "com"
    if ats not in SUPPORTED_ATS or ats == "workday":  # Workday needs the career-site URL (host + site)
        return None
    if ats == "personio":
        region = region or "de"
    if ats == "ashby":
        if not _ASHBY_NAME.match(slug):
            return None
    elif ats in ("teamtailor", "pinpoint") and "." in slug:
        host = urlsplit("https://" + slug).hostname
        if not host:
            return None
        slug = host
    elif ats == "varbi":  # the subdomain of <name>.varbi.com
        slug = slug.lower()
        if not _SUBDOMAIN.match(slug) or slug in _RESERVED_SUBDOMAINS["varbi"]:
            return None
    elif ats == "reachmee":  # installation-customer-site, e.g. "I011-853-6" (or paste the career-site URL)
        site = _REACHMEE_SLUG.match(slug)
        if not site:
            return None
        slug = f"{site.group(1).upper()}-{site.group(2)}-{site.group(3)}"
        region = _REACHMEE_DEFAULT_HOST
    elif ats == "jobylon":  # the number in emp.jobylon.com/companies/<number>-<name>
        if not (slug.isdigit() and len(slug) <= 9):
            return None
    elif not _SLUG.match(slug):
        return None
    return Target(ats=ats, slug=slug, region=region, source_url=None, name=name)


# ---------------------------------------------------------------------------
# Career-page sniffing
# ---------------------------------------------------------------------------

_ATS_URL = re.compile(
    r"(?:https?:)?//[A-Za-z0-9.-]*\b(?:greenhouse\.io|lever\.co|ashbyhq\.com|smartrecruiters\.com|recruitee\.com|"
    r"workable\.com|personio\.(?:de|com)|teamtailor\.com|easycruit\.com|myworkdayjobs\.com|myworkdaysite\.com|"
    r"bamboohr\.com|breezy\.hr|pinpointhq\.com|rippling\.com|applytojob\.com|jazz\.co|jazzhr\.com|gem\.com|"
    r"varbi\.com|reachmee\.com|jobylon\.com)\b"
    r"[^\s\x22\x27<>)\]}`,;]*",
    re.IGNORECASE,
)
# Jobylon's careers-page widget: <script>var jbl_company_id = 3142;</script> next to cdn.jobylon.com/embedder.js.
_JOBYLON_WIDGET_ID = re.compile(r"\bjbl_company_id\b\W{1,5}(\d{1,9})\b")
# Jobylon's own job pages (emp.jobylon.com/jobs/<id>-...) name their company only in a script.
_JOBYLON_PAGE_ID = re.compile(r"\bpageviewEvent\.company_id\s*=\s*(\d{1,9})\b")
_JOBYLON_JOB_LINK = re.compile(r"https?://emp\.jobylon\.com/jobs/\d+-[^\s\x22\x27<>()]*", re.IGNORECASE)
_TEAMTAILOR_MARKER = re.compile(r"teamtailor-cdn\.com|\x22generator\x22\s+content=\x22teamtailor|content=\x22teamtailor\x22", re.IGNORECASE)
_RSS_LINK = re.compile(r"href=[\x22\x27]([^\x22\x27]*?/jobs\.rss[^\x22\x27]*)[\x22\x27]", re.IGNORECASE)
# BambooHR's embed widget: <div id="BambooHR" data-domain="acme.bamboohr.com">
_BAMBOOHR_EMBED = re.compile(r"data-domain=[\x22\x27]([a-z0-9-]+)\.bamboohr\.com[\x22\x27]", re.IGNORECASE)
# A Pinpoint careers site on the company's own domain: Pinpoint assets plus a link to its postings.
_PINPOINT_MARKER = re.compile(r"(?:app|www|cdn)\.pinpointhq\.com", re.IGNORECASE)
_PINPOINT_POSTINGS = re.compile(r"href=[\x22\x27][^\x22\x27]*?/postings(?:\.json|/[^\x22\x27]*)?[\x22\x27]", re.IGNORECASE)
_ANCHOR = re.compile(r"<a\b[^>]*?href=[\x22\x27]([^\x22\x27#]+)[\x22\x27][^>]*>(.*?)</a\s*>", re.IGNORECASE | re.DOTALL)
_CAREER_HINT = re.compile(
    r"career|careers|karriere|karriar|karri\N{LATIN SMALL LETTER E WITH DIAERESIS}r|\bjobs?\b|jobb|stillinger|ledige|"
    r"vacanc|vakans|join[-_ ]?us|work[-_ ]?with[-_ ]?us|hiring|recruit|rekryt|open[-_ ]?positions|stellen|"
    r"arbeiten[-_ ]?bei|work[-_ ]?at|lediga",
    re.IGNORECASE,
)
_BACKSLASH = chr(92)


def sniff_html(page_html: str, page_url: str) -> list[Target]:
    """Find ATS boards referenced by a page (links, iframes, embed scripts, JSON blobs), most frequent first."""
    if not page_html:
        return []
    # JSON-escaped URLs (https:\/\/jobs.lever.co\/acme) and entity-escaped query strings (?site=6&amp;lang=SE).
    text = page_html.replace(_BACKSLASH + "/", "/").replace("&amp;", "&")
    counts: Counter[str] = Counter()
    found: dict[str, Target] = {}
    for match in _ATS_URL.finditer(text):
        raw = html.unescape(match.group(0)).rstrip(".")
        target = detect_target("https:" + raw if raw.startswith("//") else raw)
        if not target:
            continue
        counts[target.key] += 1
        found.setdefault(target.key, target)

    if not any(t.ats == "teamtailor" for t in found.values()) and _TEAMTAILOR_MARKER.search(text):
        rss = _RSS_LINK.search(text)
        if rss:
            rss_url = urljoin(page_url, html.unescape(rss.group(1)))
            host = (urlsplit(rss_url).hostname or "").lower()
            target = detect_target(rss_url) or (Target("teamtailor", host, None, page_url) if host else None)
            if target:
                counts[target.key] += 5
                found.setdefault(target.key, target)

    for match in _BAMBOOHR_EMBED.finditer(text):
        target = detect_target(f"https://{match.group(1)}.bamboohr.com/careers")
        if target:
            counts[target.key] += 1
            found.setdefault(target.key, target)

    if not any(t.ats == "pinpoint" for t in found.values()) and _PINPOINT_MARKER.search(text) and _PINPOINT_POSTINGS.search(text):
        host = (urlsplit(page_url).hostname or "").lower()
        if host and not detect_target(page_url):
            target = Target("pinpoint", host, None, page_url)
            counts[target.key] += 5
            found.setdefault(target.key, target)

    jobylon_ids = [match.group(1) for match in _JOBYLON_WIDGET_ID.finditer(text)]
    if (urlsplit(page_url).hostname or "").lower() == "emp.jobylon.com":
        jobylon_ids += [match.group(1) for match in _JOBYLON_PAGE_ID.finditer(text)]
    for company_id in jobylon_ids:
        target = Target("jobylon", company_id, None, page_url)
        counts[target.key] += 5
        found.setdefault(target.key, target)

    ranked = sorted(found, key=lambda key: -counts[key])
    return [found[key] for key in ranked[:3]]


def find_board_hint_link(page_html: str) -> str | None:
    """A linked ATS job page that names the board the linking page does not show.

    Careers pages that list Jobylon jobs often link only to the job pages (emp.jobylon.com/jobs/<id>-...), and only
    those pages carry the company id.
    """
    match = _JOBYLON_JOB_LINK.search((page_html or "").replace(_BACKSLASH + "/", "/"))
    return html.unescape(match.group(0)).rstrip(".") if match else None


def _registrable(host: str) -> str:
    labels = host.lower().removeprefix("www.").split(".")
    if len(labels) >= 3 and labels[-2] in {"co", "com", "org", "net", "ac", "gov", "edu"} and len(labels[-1]) == 2:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def find_careers_link(page_html: str, page_url: str) -> str | None:
    """Pick the most likely same-site careers/jobs link on a company page (one extra hop at most)."""
    base_host = urlsplit(page_url).hostname or ""
    base = _registrable(base_host)
    best: tuple[int, int, str] | None = None
    for match in _ANCHOR.finditer(page_html):
        href = html.unescape(match.group(1)).strip()
        if href.lower().startswith(("mailto:", "tel:", "javascript:")):
            continue
        absolute = urljoin(page_url, href)
        parts = urlsplit(absolute)
        host = parts.hostname or ""
        if parts.scheme not in ("http", "https") or _registrable(host) != base:
            continue
        if absolute.rstrip("/") == page_url.rstrip("/"):
            continue
        label = re.sub(r"<[^>]+>", " ", match.group(2))
        score = 0
        if _CAREER_HINT.search(parts.path) or _CAREER_HINT.search(host.split(".")[0]):
            score += 2
        if _CAREER_HINT.search(label):
            score += 1
        if score and (best is None or (score, -len(absolute)) > (best[0], best[1])):
            best = (score, -len(absolute), absolute)
    return best[2] if best else None


@dataclass
class Discovery:
    targets: list[Target] = field(default_factory=list)
    error: str | None = None
    pages_fetched: int = 0


async def discover_boards(url: str, http: HttpClient, *, max_pages: int = 2) -> Discovery:
    """Fetch a company website or careers page and find the ATS board(s) behind it (at most ``max_pages`` GETs)."""
    result = Discovery()
    page_url = url
    visited = {url.rstrip("/")}
    for page_index in range(max_pages):
        try:
            response = await http.get(
                page_url,
                accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                max_bytes=3 * 1024 * 1024,
                truncate=True,
            )
        except NotFoundError:
            result.error = f"page not found (HTTP 404): {page_url}"
            return result
        except HttpError as exc:
            result.error = f"could not load {page_url}: {exc}"
            return result
        result.pages_fetched += 1
        direct = detect_target(response.url)  # the careers URL redirected straight to a board
        if direct:
            result.targets = [replace(direct, source_url=url)]
            return result
        page_html = response.text
        found = sniff_html(page_html, response.url)
        if found:
            result.targets = [replace(t, source_url=url) for t in found]
            return result
        if page_index + 1 >= max_pages:
            break
        next_url = find_board_hint_link(page_html) or find_careers_link(page_html, response.url)
        if not next_url or next_url.rstrip("/") in visited:
            break
        visited.add(next_url.rstrip("/"))
        page_url = next_url
    result.error = (
        "no supported job board found on the page (it may load jobs with JavaScript or use an unsupported ATS) - "
        "paste the job-board URL instead, e.g. https://boards.greenhouse.io/<company>"
    )
    return result
