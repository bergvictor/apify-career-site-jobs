import pytest

from src.countries import country_code_from_name, guess_country, resolve_location_term
from src.normalize import (
    classify_seniority,
    html_to_text,
    infer_workplace,
    make_salary,
    normalize_employment_type,
    normalize_workplace,
    parse_datetime,
    sanitize_html,
    seniority_from_hint,
    text_to_html,
    to_number,
)

LEVER_STYLE = (
    "<div>\n<p>We design Spotify&rsquo;s consumer experience.</p>\n</div>"
    "<h3>What you'll do</h3><ul><li>\n<p>Develop <b>mobile</b> components.</p>\n</li><li><p>Own&nbsp;quality</p></li><li></li></ul>"
    "<p>Apply&nbsp;now!</p><script>alert(1)</script><style>p{color:red}</style>"
)


def test_html_to_text_paragraphs_bullets_and_entities() -> None:
    text = html_to_text(LEVER_STYLE)
    assert text == "We design Spotify\N{RIGHT SINGLE QUOTATION MARK}s consumer experience.\n\nWhat you'll do\n- Develop mobile components.\n- Own quality\n\nApply now!"
    assert "<" not in text and "&" not in text and "alert" not in text


def test_html_to_text_handles_breaks_tables_and_empty() -> None:
    assert html_to_text("Line one<br>Line two<br/><br/>Line three") == "Line one\nLine two\n\nLine three"
    assert html_to_text("<table><tr><td>A</td><td>B</td></tr></table>") == "A B"
    assert html_to_text("") is None
    assert html_to_text("<p>&nbsp;</p>") is None


def test_sanitize_html_keeps_formatting_only() -> None:
    markup = '<p style="color:red" onclick="x()">Hi <a href="https://example.com" target="_blank">link</a> <a href="javascript:alert(1)">bad</a></p><script>x</script><p></p>'
    assert sanitize_html(markup) == '<p>Hi <a href="https://example.com">link</a> <a>bad</a></p>'


def test_sanitize_html_drops_contact_links_and_filters_text() -> None:
    markup = '<p>Mail <a href="mailto:jane@example.com">jane@example.com</a></p>'
    result = sanitize_html(markup, text_filter=lambda t: t.replace("jane@example.com", "[email redacted]"), drop_contact_links=True)
    assert result == "<p>Mail <a>[email redacted]</a></p>"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1782214185805, "2026-06-23T11:29:45Z"),  # Lever epoch ms
        ("2026-07-22T05:37:08-04:00", "2026-07-22T09:37:08Z"),  # Greenhouse
        ("2026-10-10T14:19:07.559Z", "2026-10-10T14:19:07Z"),  # SmartRecruiters
        ("2026-10-01 09:00:00 UTC", "2026-10-01T09:00:00Z"),  # Recruitee
        ("2026-10-06", "2026-10-06T00:00:00Z"),  # Workable
        ("Fri, 24 Jul 2026 09:05:16 +0200", "2026-07-24T07:05:16Z"),  # Teamtailor RSS
        ("2022-07-22T13:16:24+00:00", "2022-07-22T13:16:24Z"),  # Personio
        ("07/17/2026", "2026-07-17T00:00:00Z"),
        ("17.07.2026", "2026-07-17T00:00:00Z"),
        ("not a date", None),
        (None, None),
        ("", None),
    ],
)
def test_parse_datetime(value, expected) -> None:
    assert parse_datetime(value) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (("FullTime",), "full-time"),
        (("Permanent",), "full-time"),
        (("Full Time Contractor",), "contract"),
        (("fulltime_fixed_term",), "temporary"),
        (("parttime_permanent",), "part-time"),
        (("Intern",), "internship"),
        (("working_student", "part-time"), "internship"),
        (("permanent", "full-time"), "full-time"),
        (("Fast ansatt",), "full-time"),
        (("Deltid",), "part-time"),
        (("Vikariat",), "temporary"),
        ((None,), None),
        (("Something else",), None),
    ],
)
def test_employment_type(raw, expected) -> None:
    assert normalize_employment_type(*raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("OnSite", "onsite"), ("onsite", "onsite"), ("Remote", "remote"), ("fully", "remote"), ("Hybrid", "hybrid"),
     ("none", "onsite"), ("unspecified", None), ("temporary", None), (None, None)],
)
def test_normalize_workplace(raw, expected) -> None:
    assert normalize_workplace(raw) == expected


def test_infer_workplace_from_location_and_title() -> None:
    assert infer_workplace(["Remote - Germany"]) == "remote"
    assert infer_workplace(["Hybrid - London"]) == "hybrid"
    assert infer_workplace(["London"], "Data Engineer (Remote)") == "remote"
    assert infer_workplace(["Oslo"], "Data Engineer \N{EN DASH} Remote") == "remote"
    assert infer_workplace(["Oslo"], "Remote Sensing Scientist") is None
    assert infer_workplace(["Berlin"], "Engineer") is None


@pytest.mark.parametrize(
    ("title", "level"),
    [
        ("Senior Product Manager", "senior"),  # IC "product manager" is not a people manager
        ("Product Manager", "mid"),
        ("Associate Product Manager", "junior"),
        ("Engineering Manager", "manager"),
        ("Staff Software Engineer", "lead"),
        ("Principal Engineer", "lead"),
        ("Tech Lead, Payments", "lead"),
        ("Lead Generation Specialist", "mid"),
        ("Software Engineer II", "mid"),
        ("Software Engineer", "mid"),
        ("Sr. Data Engineer", "senior"),
        ("Junior Developer", "junior"),
        ("Graduate Engineer 2027", "junior"),
        ("Summer Intern 2027", "intern"),
        ("Werkstudent (m/w/d) Marketing", "intern"),
        ("Internal Audit Manager", "manager"),
        ("Head of Design", "director"),
        ("Senior Director, Finance", "director"),
        ("VP of Sales", "executive"),
        ("Chief Technology Officer", "executive"),
        ("Daglig leder", "executive"),
        ("Avdelingsleder", "manager"),
        ("Butikksjef", "manager"),
        ("Teamleder kundeservice", "lead"),
        ("Seniorr\N{LATIN SMALL LETTER A WITH RING ABOVE}dgiver", "senior"),
        ("L\N{LATIN SMALL LETTER AE}rling elektriker", "intern"),
        ("Staff Accountant", "mid"),
        ("Remote Sensing Scientist", "mid"),
    ],
)
def test_seniority_from_title(title: str, level: str) -> None:
    assert classify_seniority(title) == level


def test_seniority_uses_ats_hint_when_title_has_no_marker() -> None:
    assert classify_seniority("Supply Chain Associate II", None) == "mid"
    assert classify_seniority("Account Executive", seniority_from_hint("entry_level")) == "junior"
    assert classify_seniority("Senior Engineer", seniority_from_hint("entry_level")) == "senior"  # title wins
    assert seniority_from_hint("mid_senior_level") == "mid"
    assert seniority_from_hint("Internship") == "intern"
    assert seniority_from_hint("not_applicable") is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [("70000", 70000), ("70,000", 70000), ("70 000", 70000), ("1.234.567", 1234567), ("1.234,50", 1234.5),
     ("70000.5", 70000.5), (211400, 211400), ("abc", None), (None, None), (True, None)],
)
def test_to_number(value, expected) -> None:
    assert to_number(value) == expected


def test_make_salary() -> None:
    assert make_salary("165000", 190000, "usd", "Annual Base Salary Range:") == {
        "min": 165000, "max": 190000, "currency": "USD", "interval": "year", "text": None}
    assert make_salary(10, 5, "NOK", "per-month-salary")["min"] == 5  # swapped
    assert make_salary(None, 0, "USD", "year") is None


@pytest.mark.parametrize(
    ("location", "code"),
    [
        ("San Francisco, CA", "US"),
        ("San Francisco, CA \N{BULLET} New York, NY \N{BULLET} United States", "US"),
        ("Berlin, DE", "DE"),  # a known city beats the Delaware state code
        ("Birmingham, AL", "US"),
        ("Oslo, NO", "NO"),
        ("Toronto, ON", "CA"),
        ("Remote - Germany", "DE"),
        ("Remote (Sweden)", "SE"),
        ("K\N{LATIN SMALL LETTER O WITH STROKE}benhavn", "DK"),
        ("Tbilisi, Georgia", "GE"),
        ("Atlanta, Georgia", "US"),
        ("Remote", None),
        ("Remote - EMEA", None),
        ("North America", None),
        ("Europe", None),
    ],
)
def test_guess_country(location: str, code: str | None) -> None:
    assert guess_country(location) == code


def test_country_name_lookup() -> None:
    assert country_code_from_name("United Kingdom") == "GB"
    assert country_code_from_name("br") == "BR"
    assert country_code_from_name("European Union") is None
    assert resolve_location_term("Norge") == "NO"
    assert resolve_location_term("UK") == "GB"
    assert resolve_location_term("Oslo") is None


def test_text_to_html_paragraphs_line_breaks_and_bullets() -> None:
    text = "Arbetsuppgifter\nUndervisning & handledning\n\n\n\nKrav\n\n - Doktorsexamen\n - Goda kunskaper i <Python>\nMeriterande"
    markup = text_to_html(text)
    assert markup == (
        "<p>Arbetsuppgifter<br>Undervisning &amp; handledning</p><p>Krav</p>"
        "<ul><li>Doktorsexamen</li><li>Goda kunskaper i &lt;Python&gt;</li></ul><p>Meriterande</p>"
    )
    assert html_to_text(markup) == (
        "Arbetsuppgifter\nUndervisning & handledning\n\nKrav\n- Doktorsexamen\n- Goda kunskaper i <Python>\n\nMeriterande"
    )


def test_text_to_html_empty() -> None:
    assert text_to_html(None) is None
    assert text_to_html(" \n\n ") is None
