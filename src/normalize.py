"""Normalization helpers: HTML to clean text, safe HTML, dates, employment/workplace types, seniority, salary."""

from __future__ import annotations

import html
import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any

from .countries import fold

# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------

# Zero-width and soft-hyphen characters that editors leave in job ads.
_INVISIBLE = dict.fromkeys(
    map(
        ord,
        "\N{ZERO WIDTH SPACE}\N{ZERO WIDTH NON-JOINER}\N{ZERO WIDTH JOINER}"
        "\N{WORD JOINER}\N{ZERO WIDTH NO-BREAK SPACE}\N{SOFT HYPHEN}",
    ),
    None,
)
_NBSP = "\N{NO-BREAK SPACE}"
# Unicode spaces (en quad .. hair space, narrow nbsp, medium math space, ideographic space).
_SPACE_RUN = re.compile(r"[ \t\f\v\N{EN QUAD}-\N{HAIR SPACE}\N{NARROW NO-BREAK SPACE}\N{MEDIUM MATHEMATICAL SPACE}\N{IDEOGRAPHIC SPACE}]+")


def clean_str(value: Any) -> str | None:
    """Trim and collapse whitespace, decode entities; return None for empty values."""
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    value = html.unescape(value).translate(_INVISIBLE)
    value = re.sub(r"\s+", " ", value).strip()
    return value or None


def unique(values: Iterable[Any]) -> list[Any]:
    """Order-preserving de-duplication that drops empty values (case-insensitive for strings)."""
    seen: set[Any] = set()
    out: list[Any] = []
    for value in values:
        if value is None or value == "":
            continue
        key = value.casefold() if isinstance(value, str) else value
        if key in seen:
            continue
        seen.add(key)
        out.append(value)
    return out


def to_number(value: Any) -> int | float | None:
    """Parse numbers such as 70000, '70,000', '70 000', '1.234.567', '1.234,50' or '70000.5'."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = re.sub(r"[^\d.,-]", "", str(value))
        if not text or not re.search(r"\d", text):
            return None
        if "," in text and "." in text:
            decimal = "," if text.rfind(",") > text.rfind(".") else "."
            thousands = "." if decimal == "," else ","
            text = text.replace(thousands, "").replace(decimal, ".")
        elif text.count(",") > 1 or text.count(".") > 1:
            text = text.replace(",", "").replace(".", "")
        elif "," in text or "." in text:
            sep = "," if "," in text else "."
            head, _, tail = text.rpartition(sep)
            # One separator followed by exactly three digits is a thousands separator.
            text = f"{head}{tail}" if len(tail) == 3 else f"{head}.{tail}"
        try:
            number = float(text)
        except ValueError:
            return None
    if number != number or number in (float("inf"), float("-inf")):  # NaN / inf
        return None
    return int(number) if number.is_integer() else round(number, 2)


# ---------------------------------------------------------------------------
# HTML -> text
# ---------------------------------------------------------------------------

_SKIP_TAGS = {
    "script", "style", "noscript", "template", "svg", "head", "title", "iframe", "object", "embed", "form",
    "button", "select", "textarea",
}
_BLOCK_TAGS = {
    "p", "div", "section", "article", "header", "footer", "main", "aside", "nav", "ul", "ol", "dl", "dt", "dd",
    "table", "thead", "tbody", "tfoot", "tr", "blockquote", "pre", "hr", "figure", "figcaption", "address",
    "h1", "h2", "h3", "h4", "h5", "h6",
}
_VOID_TAGS = {"br", "hr", "img", "input", "meta", "link", "wbr", "col", "area", "base", "source", "track"}
_NEWLINE = "\n"


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0
        self._pending_bullet = False  # inside <li>, before its first text

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP_TAGS:
            if tag not in _VOID_TAGS:
                self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "li":
            self.parts.append(_NEWLINE)
            self._pending_bullet = True
        elif tag == "br":
            if not self._pending_bullet:
                self.parts.append(_NEWLINE)
        elif tag in _BLOCK_TAGS:
            if not self._pending_bullet:
                self.parts.append(_NEWLINE * 2)
        elif tag in ("td", "th"):
            self.parts.append(" ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if tag == "li":
            self._pending_bullet = False
            self.parts.append(_NEWLINE)
        elif tag in _BLOCK_TAGS and not self._pending_bullet:
            self.parts.append(_NEWLINE)

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        collapsed = re.sub(r"\s+", " ", data)
        if not collapsed.strip():
            if not self._pending_bullet:
                self.parts.append(collapsed)
            return
        if self._pending_bullet:
            self.parts.append("- ")
            collapsed = collapsed.lstrip()
            self._pending_bullet = False
        self.parts.append(collapsed)


def html_to_text(markup: str | None) -> str | None:
    """Convert job-description HTML to readable plain text (paragraphs, '- ' bullets, no tags or entities)."""
    if not markup:
        return None
    parser = _TextExtractor()
    try:
        parser.feed(markup)
        parser.close()
    except Exception:  # noqa: BLE001 - malformed HTML: fall back to a crude tag strip
        return clean_str(re.sub(r"<[^>]+>", " ", markup))
    text = "".join(parser.parts).translate(_INVISIBLE).replace(_NBSP, " ")
    lines: list[str] = []
    for line in text.split(_NEWLINE):
        line = _SPACE_RUN.sub(" ", line).strip()
        if line in ("-", "*", "\N{BULLET}"):
            continue
        if line.startswith("- "):
            item = line[2:].lstrip("\N{BULLET}\N{MIDDLE DOT}*-\N{EN DASH} ").strip()
            if not item:
                continue
            line = f"- {item}"
        lines.append(line)
    collapsed = re.sub(r"\n{3,}", "\n\n", _NEWLINE.join(lines)).strip()
    # Keep list items together (no blank line before a bullet).
    collapsed = re.sub(r"\n\n(?=- )", _NEWLINE, collapsed)
    return collapsed or None


# ---------------------------------------------------------------------------
# Safe HTML (descriptionFormat = "html" / "both")
# ---------------------------------------------------------------------------

_ALLOWED_TAGS = {
    "a", "abbr", "b", "blockquote", "br", "code", "dd", "div", "dl", "dt", "em", "h1", "h2", "h3", "h4", "h5",
    "h6", "hr", "i", "li", "ol", "p", "pre", "s", "small", "span", "strong", "sub", "sup", "table", "tbody",
    "td", "tfoot", "th", "thead", "tr", "u", "ul",
}
_ALLOWED_ATTRS = {"a": {"href"}, "td": {"colspan", "rowspan"}, "th": {"colspan", "rowspan"}}


class _Sanitizer(HTMLParser):
    def __init__(self, text_filter: Callable[[str], str] | None, drop_contact_links: bool) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skip_depth = 0
        self._text_filter = text_filter
        self._drop_contact_links = drop_contact_links

    def _attrs(self, tag: str, attrs: list[tuple[str, str | None]]) -> str:
        allowed = _ALLOWED_ATTRS.get(tag, set())
        rendered: list[str] = []
        for name, value in attrs:
            if name not in allowed or value is None:
                continue
            value = value.strip()
            if name == "href":
                lowered = value.lower()
                if lowered.startswith(("mailto:", "tel:", "sms:")):
                    if self._drop_contact_links:
                        continue
                elif not lowered.startswith(("http://", "https://")):
                    continue
            rendered.append(f' {name}="{html.escape(value, quote=True)}"')
        return "".join(rendered)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP_TAGS:
            if tag not in _VOID_TAGS:
                self._skip_depth += 1
            return
        if self._skip_depth or tag not in _ALLOWED_TAGS:
            return
        if tag in ("br", "hr"):
            self.out.append(f"<{tag}>")
            return
        self.out.append(f"<{tag}{self._attrs(tag, attrs)}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth or tag not in _ALLOWED_TAGS or tag in ("br", "hr"):
            return
        self.out.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        data = data.translate(_INVISIBLE)
        if self._text_filter:
            data = self._text_filter(data)
        self.out.append(html.escape(data, quote=False))


_EMPTY_ELEMENT = re.compile(r"<(p|span|div|strong|b|em|i|u|li|ul|ol)>(?:\s|&nbsp;|\N{NO-BREAK SPACE}|<br>)*</\1>")


def sanitize_html(
    markup: str | None,
    *,
    text_filter: Callable[[str], str] | None = None,
    drop_contact_links: bool = False,
) -> str | None:
    """Return description HTML restricted to formatting tags, without styles, scripts or tracking attributes."""
    if not markup:
        return None
    sanitizer = _Sanitizer(text_filter, drop_contact_links)
    try:
        sanitizer.feed(markup)
        sanitizer.close()
    except Exception:  # noqa: BLE001
        text = html_to_text(markup)
        return f"<p>{html.escape(text)}</p>" if text else None
    result = "".join(sanitizer.out)
    for _ in range(3):  # nested empty wrappers left over from editors
        result = _EMPTY_ELEMENT.sub("", result)
    result = re.sub(r"\n{3,}", "\n\n", result).strip()
    return result or None


def unescape_html_payload(value: str | None) -> str | None:
    """Greenhouse returns description HTML entity-escaped ('&lt;p&gt;'); turn it back into HTML."""
    if not value:
        return None
    if "&lt;" in value and "<" not in value:
        return html.unescape(value)
    return value


_TEXT_BULLET = re.compile(r"^(?:[-*\N{BULLET}\N{MIDDLE DOT}\N{EN DASH}])\s+")


def text_to_html(text: str | None) -> str | None:
    """A plain-text job ad (blank lines between paragraphs, '- ' bullets) as simple HTML.

    Feeds that only carry plain text (Varbi) then go through the same text / HTML output path as every other ATS.
    """
    if not text or not text.strip():
        return None
    parts: list[str] = []
    paragraph: list[str] = []
    bullets: list[str] = []

    def flush() -> None:
        if paragraph:
            parts.append("<p>" + "<br>".join(html.escape(line, quote=False) for line in paragraph) + "</p>")
            paragraph.clear()
        if bullets:
            parts.append("<ul>" + "".join(f"<li>{html.escape(item, quote=False)}</li>" for item in bullets) + "</ul>")
            bullets.clear()

    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = _SPACE_RUN.sub(" ", raw_line.translate(_INVISIBLE).replace(_NBSP, " ")).strip()
        if not line:
            flush()
            continue
        bullet = _TEXT_BULLET.match(line)
        if bullet:
            if paragraph:
                flush()
            bullets.append(line[bullet.end():])
        else:
            if bullets:
                flush()
            paragraph.append(line)
    flush()
    return "".join(parts) or None


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------

def to_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_datetime(value: Any) -> str | None:
    """Parse the date formats used by the supported ATS into ISO 8601 UTC ('2026-10-11T07:00:00Z')."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and re.fullmatch(r"\d{10,13}", value.strip())):
            number = float(value)
            seconds = number / 1000 if number > 1e11 else number  # Lever uses epoch milliseconds
            return to_iso(datetime.fromtimestamp(seconds, tz=UTC))
        text = str(value).strip()
        # "2026-10-01 09:00:00 UTC" (Recruitee) and "2026-06-22 22:41:55" (EasyCruit, no zone -> UTC)
        text = re.sub(r"\s+UTC$", "+00:00", text)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return to_iso(datetime.fromisoformat(text))
        if re.match(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", text):
            return to_iso(datetime.fromisoformat(text.replace("Z", "+00:00")))
        if re.fullmatch(r"\d{1,2}[./]\d{1,2}[./]\d{4}", text):  # 07/17/2026 (US) or 17.07.2026 (EU)
            first, second, year = (int(x) for x in re.split(r"[./]", text))
            month, day = (first, second) if "/" in text and first <= 12 else (second, first)
            return to_iso(datetime(year, month, day, tzinfo=UTC))
        return to_iso(parsedate_to_datetime(text))  # RFC 822 (RSS pubDate)
    except (ValueError, TypeError, OverflowError, IndexError):
        return None


def days_ago(iso_value: str | None, now: datetime) -> float | None:
    if not iso_value:
        return None
    try:
        dt = datetime.fromisoformat(iso_value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (now - dt) / timedelta(days=1)


# ---------------------------------------------------------------------------
# Employment type / workplace type
# ---------------------------------------------------------------------------

EMPLOYMENT_TYPES = ("full-time", "part-time", "contract", "temporary", "internship", "volunteer")

_EMPLOYMENT_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("internship", re.compile(
        r"\b(intern|internship|praktik\w*|werkstudent\w*|working student|student\w*|trainee\w*|traineeship|"
        r"apprentice\w*|laerling|larling|lærling|thesis|exjobb|co ?op)\b")),
    ("contract", re.compile(r"\b(contract|contractor|freelance\w*|frilans\w*|consultant|consulting|b2b|selvstendig)\b")),
    ("temporary", re.compile(
        r"\b(temporary|temp|fixed term|short term|seasonal|vikariat|vikar|midlertidig\w*|engasjement|befristet|"
        r"tidsbegrenset|tidsbegransad|visstid\w*|sesong\w*|summer job|sommerjobb|sommarjobb)\b")),
    ("part-time", re.compile(r"\b(part time|parttime|part|deltid\w*|teilzeit|halbtags|minijob)\b")),
    ("full-time", re.compile(
        r"\b(full time|fulltime|full|permanent|fast|fast ansatt|fast stilling|heltid\w*|vollzeit|regular|"
        r"tillsvidare\w*|unbefristet|festanstellung|festangestellte?|fastanst\w*)\b")),
    ("volunteer", re.compile(r"\b(volunteer|frivillig\w*|ehrenamt\w*)\b")),
]


def normalize_employment_type(*raw_values: Any) -> str | None:
    """Map raw ATS employment types ('FullTime', 'fulltime_fixed_term', 'Fast ansatt', ...) to a fixed set."""
    parts: list[str] = []
    for raw in raw_values:
        if raw is None or isinstance(raw, bool):
            continue
        text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(raw))  # FullTime -> Full Time
        parts.append(fold(text).replace("_", " ").replace("-", " "))
    combined = " ".join(p for p in parts if p)
    if not combined:
        return None
    for label, pattern in _EMPLOYMENT_RULES:
        if pattern.search(combined):
            return label
    return None


_REMOTE_TEXT = re.compile(
    r"\b(fully remote|remote|work from home|wfh|anywhere|hjemmekontor|distans\w*|fernarbeit|homeoffice|"
    r"home office|tele ?work\w*|teletrabajo|teletravail)\b"
)
_HYBRID_TEXT = re.compile(r"\bhybrid\w*\b")
# In titles only explicit markers count ("Engineer (Remote)", "Engineer - Remote"), not "Remote Sensing".
_TITLE_REMOTE = re.compile(r"(?:[(\[|,/-]\s*(?:fully\s+|100%\s*)?remote\b)|(?:\bremote\s*[)\]])|(?:\bremote\s+[|-]\s)")
_TITLE_HYBRID = re.compile(r"(?:[(\[|,/-]\s*hybrid\b)|(?:\bhybrid\s*[)\]])")


def normalize_workplace(raw: Any) -> str | None:
    """Map explicit ATS workplace values ('OnSite', 'remote', 'fully', 'hybrid') to remote/hybrid/onsite."""
    if raw is None or isinstance(raw, bool):
        return None
    text = fold(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(raw))).replace("_", " ").replace("-", " ")
    if not text or text in ("unspecified", "not specified", "unknown", "n/a", "temporary"):
        return None
    if "hybrid" in text:
        return "hybrid"
    if "remote" in text or text in ("fully", "anywhere"):
        return "remote"
    if text in ("onsite", "on site", "in office", "office", "none", "in person", "on premises"):
        return "onsite"
    return None


def _dash_normalize(text: str) -> str:
    return text.replace("\N{EN DASH}", "-").replace("\N{EM DASH}", "-")


def infer_workplace(location_texts: Iterable[str | None], title: str | None = None) -> str | None:
    """Fallback when the ATS has no explicit field: look for 'Remote'/'Hybrid' in locations, then the title."""
    for text in location_texts:
        if not text:
            continue
        folded = fold(text)
        if _HYBRID_TEXT.search(folded):
            return "hybrid"
        if _REMOTE_TEXT.search(folded):
            return "remote"
    if title:
        folded_title = _dash_normalize(fold(title))
        if _TITLE_HYBRID.search(folded_title):
            return "hybrid"
        if _TITLE_REMOTE.search(folded_title):
            return "remote"
    return None


# ---------------------------------------------------------------------------
# Seniority (heuristic, documented in the README)
# ---------------------------------------------------------------------------

SENIORITY_LEVELS = ("intern", "junior", "mid", "senior", "lead", "manager", "director", "executive")

# "<X> Manager" titles that are usually individual-contributor roles, so they are not "manager".
_IC_MANAGER = re.compile(
    r"\b(product|program|programme|project|prosjekt|projekt|account|key account|customer success|success|partner|"
    r"partnership|partnerships|community|social media|content|relationship|territory|channel|alliance|alliances|"
    r"technical account|case|category|brand|campaign|marketing|portfolio|release|delivery|implementation|"
    r"onboarding|change|property|event|events|office|vendor)\s+manager\b"
)

_SENIORITY_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("intern", re.compile(
        r"\b(intern|interns|internship|praktikant\w*|praktikum|werkstudent\w*|working student|"
        r"summer (job|student|intern\w*)|sommer(jobb|vikar|student)\w*|sommarjobb\w*|sommarvikarie\w*|stagiaire|"
        r"apprentice\w*|apprenticeship|laerling\w*|larling\w*|lærling\w*|student assistant|studentassistent\w*|"
        r"thesis|exjobb\w*|masteroppgave|ferievikar\w*)\b")),
    ("executive", re.compile(
        r"\b(chief [a-z ]{0,30}officer|ceo|cto|cfo|coo|cmo|cio|cpo|ciso|chro|cco|vp|svp|evp|vice president|"
        r"president|managing director|founder|co ?founder|daglig leder|administrerende direktor|adm\.? dir\w*|"
        r"verkstallande direktor|vd|konsernsjef|koncernchef|geschaftsfuhrer\w*|geschaeftsfuehrer\w*)\b")),
    ("director", re.compile(
        r"\b(director|direktor\w*|head of|head,|general manager|country manager|chief of staff|bereichsleiter\w*|"
        r"abteilungsleiter\w*|avdelingsdirektor\w*|divisjonsdirektor\w*|fagdirektor\w*|"
        r"(okonomi|finans|it|hr|personal|salgs|markeds|kommunikasjons|teknisk|drifts)direktor\w*)\b")),
    ("manager", re.compile(
        r"\b(manager|managers|mgr|supervisor|foreman|formann|arbetsledare|\w{3,}(sjef|chef)|"
        r"(avdelings|seksjons|enhets|kontor|butikks|omrade|region|fag|produkt)leder\w*|"
        r"(avdelnings|enhets|grupp|sektions|omrades|region)chef\w*|"
        r"(abteilungs|bereichs|gruppen|team)leiter\w*|leder|ledare|leiter|leiterin|sjef)\b")),
    ("lead", re.compile(
        r"\b(lead|leads|team ?lead\w*|tech ?lead|principal|staff(?! (accountant|nurse|pharmacist|assistant|"
        r"attorney|writer|auditor|member|scheduler|physician))|distinguished|teamleder\w*|teamledare|"
        r"gruppeleder\w*|fagansvarlig)\b")),
    ("senior", re.compile(
        r"\b(senior\w*|sr|snr|erfaren\w*|experienced|"
        r"(engineer|developer|analyst|scientist|specialist|consultant|designer|accountant|associate|administrator|"
        r"technician|representative|recruiter|counsel|attorney)\s+(iii|iv|v))\b")),
    ("junior", re.compile(
        r"\b(junior\w*|jr|entry ?level|graduate|grad|new grad|nyutdannet|nyutdannede|nyexaminerad\w*|trainee\w*|"
        r"associate(?! (director|manager|vice|partner|principal|general counsel|professor|dean|creative director|ii\b|iii\b|iv\b))|"
        r"assistant(?! (manager|director|professor|vice|general counsel|principal|controller))|"
        r"(engineer|developer|analyst|scientist|specialist|consultant|designer|accountant|technician|"
        r"representative)\s+i)\b")),
    ("mid", re.compile(
        r"\b((engineer|developer|analyst|scientist|specialist|consultant|designer|accountant|associate|"
        r"technician|representative)\s+ii|mid ?level|intermediate|medior)\b")),
]

_LEAD_EXCEPTIONS = re.compile(r"\blead (generation|gen|qualification|nurtur\w*)\b")


def seniority_from_title(title: str | None) -> str | None:
    """Level from title keywords (English + Norwegian/Swedish/Danish/German), or None if no marker."""
    if not title:
        return None
    text = _dash_normalize(fold(title)).replace("-", " ")
    text = re.sub(r"[^\w&,./()' ]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    for level, pattern in _SENIORITY_RULES:
        if level == "manager":
            haystack = _IC_MANAGER.sub(" ", text)  # 'Senior Product Manager' is an IC title
        elif level == "lead":
            haystack = _LEAD_EXCEPTIONS.sub(" ", text)
        else:
            haystack = text
        if pattern.search(haystack):
            return level
    return None


def seniority_from_hint(raw: Any) -> str | None:
    """Map ATS experience levels (SmartRecruiters, Workable, Recruitee, Personio) to our levels."""
    if not raw or not isinstance(raw, str):
        return None
    text = fold(raw).replace("_", " ").replace("-", " ")
    if re.search(r"\b(intern\w*|student\w*|working student)\b", text):
        return "intern"
    if re.search(r"\bexecutive\b", text):
        return "executive"
    if re.search(r"\bdirector\b", text):
        return "director"
    if re.search(r"\bmanager\b", text):
        return "manager"
    if re.search(r"\b(entry|junior|graduate|associate|beginner)\b", text):
        return "junior"
    if re.search(r"\bsenior\b", text) and not re.search(r"\bmid\b", text):
        return "senior"
    if re.search(r"\b(mid|experienced|intermediate|professional)\b", text):
        return "mid"
    return None


def classify_seniority(title: str | None, hint: str | None = None) -> str:
    """Title keywords first, then the ATS's own level, else 'mid' (no level marker found)."""
    return seniority_from_title(title) or hint or "mid"


# ---------------------------------------------------------------------------
# Salary
# ---------------------------------------------------------------------------

def normalize_interval(raw: Any) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    text = fold(raw).replace("_", " ").replace("-", " ")
    if re.search(r"\b(year\w*|annual\w*|annum|yr|yearly|arlig|jahr\w*|ars\w*)\b|per year", text):
        return "year"
    if re.search(r"\b(month\w*|monthly|maned\w*|manad\w*|monat\w*)\b", text):
        return "month"
    if re.search(r"\b(week\w*|weekly|uke\w*|vecka|woche)\b", text):
        return "week"
    if re.search(r"\b(day|daily|days|dag|tag)\b", text):
        return "day"
    if re.search(r"\b(hour\w*|hourly|hr|time|timme|stunde)\b", text):
        return "hour"
    return None


_CURRENCY_CODE = re.compile(
    r"\b(USD|EUR|GBP|CAD|AUD|NZD|CHF|SEK|NOK|DKK|ISK|PLN|CZK|HUF|RON|INR|JPY|SGD|HKD|BRL|MXN|ZAR|ILS|AED)\b", re.IGNORECASE
)
_CURRENCY_SIGNS = {"\N{EURO SIGN}": "EUR", "\N{POUND SIGN}": "GBP", "\N{INDIAN RUPEE SIGN}": "INR"}
# "$" alone means the local dollar only where that is unambiguous.
_DOLLAR_BY_COUNTRY = {"US": "USD", "CA": "CAD", "AU": "AUD", "NZ": "NZD"}
_SALARY_NOISE = re.compile(r"\b401\s*\(?k\)?|\d+(?:[.,]\d+)?\s*%", re.IGNORECASE)
_SALARY_NUMBER = re.compile(
    r"(?<![\w.,])(\d{1,3}(?:[,.\N{NO-BREAK SPACE}\N{NARROW NO-BREAK SPACE} ]\d{3})+|\d+)(?:[.,](\d{1,2}))?(?!\d)"
    r"(?:\s*([km])(?![a-z]))?",
    re.IGNORECASE,
)
_UP_TO = re.compile(r"(?:up to|max(?:imum)?|opp til|upp till|bis zu)\s*\W{0,3}$", re.IGNORECASE)
_FROM = re.compile(r"(?:from|starting at|min(?:imum)?|fra|fr\N{LATIN SMALL LETTER A WITH RING ABOVE}n|ab)\s*\W{0,3}$", re.IGNORECASE)


def _text_interval(text: str) -> str | None:
    folded = fold(text)
    rules = (
        ("year", r"(?:/|\bper\b|\ban?\b)\s*(?:year|yr|annum)\b|\bannual\w*|\byearly\b|\bp\.?\s?a\.?(?!\w)"),
        ("hour", r"(?:/|\bper\b|\ban?\b)\s*(?:hour|hr|h)\b|\bhourly\b"),
        ("month", r"(?:/|\bper\b|\ba\b)\s*(?:month|mo|mth|mnd)\b|\bmonthly\b|\bmaned\w*|\bmanad\w*|\bmonat\w*"),
        ("week", r"(?:/|\bper\b|\ba\b)\s*(?:week|wk)\b|\bweekly\b"),
        ("day", r"(?:/|\bper\b|\ba\b)\s*day\b|\bdaily\b"),
    )
    for interval, pattern in rules:
        if re.search(pattern, folded):
            return interval
    return None


def parse_salary_text(text: Any, country: str | None = None) -> dict[str, Any] | None:
    """Salary from a published free-text range such as '$75,000 - $95,000 / year' or '90,000-125,000'.

    Conservative: needs a currency, an amount of at least 1,000 or a stated interval, and keeps the original
    text in ``text``. The currency is only filled when the text states it ('$' counts for US/CA/AU/NZ jobs).
    """
    raw = clean_str(text)
    if not raw or len(raw) > 300:
        return None
    cleaned = _SALARY_NOISE.sub(" ", raw)
    amounts: list[tuple[float, bool, int]] = []  # (value, has_multiplier, position)
    for match in _SALARY_NUMBER.finditer(cleaned):
        whole, decimals, suffix = match.groups()
        value = to_number(whole)
        if value is None:
            continue
        if decimals:
            value = float(f"{value}.{decimals}")
        multiplier = {"k": 1_000, "m": 1_000_000}.get((suffix or "").lower(), 1)
        amounts.append((value * multiplier, multiplier > 1, match.start()))
        if len(amounts) == 2:
            break
    if not amounts:
        return None
    currency = next((code for sign, code in _CURRENCY_SIGNS.items() if sign in raw), None)
    code_match = _CURRENCY_CODE.search(raw)
    if code_match:
        currency = code_match.group(1).upper()
    elif currency is None and "$" in raw:
        currency = _DOLLAR_BY_COUNTRY.get((country or "").upper())
    interval = _text_interval(raw)
    values = [value for value, _, _ in amounts]
    if len(amounts) == 2 and amounts[1][1] and not amounts[0][1] and amounts[0][0] * 1_000 <= amounts[1][0]:
        values[0] = amounts[0][0] * 1_000  # "80-100k" means 80k-100k
    if currency is None and max(values) < 1_000 and interval is None and "$" not in raw:
        return None
    if len(values) == 2:
        lo, hi = values
    else:
        before = cleaned[: amounts[0][2]]
        after = cleaned[amounts[0][2]:].lstrip("0123456789,. kKmM")
        if _UP_TO.search(before):
            lo, hi = None, values[0]
        elif _FROM.search(before) or after.startswith("+"):
            lo, hi = values[0], None
        else:
            lo = hi = values[0]
    return make_salary(lo, hi, currency, interval, raw)


def make_salary(minimum: Any, maximum: Any, currency: Any, interval: Any, text: Any = None) -> dict[str, Any] | None:
    """Build the normalized salary object; None when the ATS gave no usable amount."""
    lo, hi = to_number(minimum), to_number(maximum)
    if lo is not None and lo <= 0:
        lo = None
    if hi is not None and hi <= 0:
        hi = None
    if lo is None and hi is None:
        return None
    if lo is not None and hi is not None and lo > hi:
        lo, hi = hi, lo
    currency_code = clean_str(currency)
    return {
        "min": lo,
        "max": hi,
        "currency": currency_code.upper() if currency_code and len(currency_code) == 3 else currency_code,
        "interval": normalize_interval(interval) if isinstance(interval, str) else None,
        "text": clean_str(text),
    }
