import pytest

from src.redact import EMAIL_PLACEHOLDER as EMAIL
from src.redact import PHONE_PLACEHOLDER as PHONE
from src.redact import RedactionStats, redact_text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Questions? Contact jane.doe@example.com or +47 912 34 567.", f"Questions? Contact {EMAIL} or {PHONE}."),
        ("Send your CV to jobs@acme.co.uk (subject: Engineer).", f"Send your CV to {EMAIL} (subject: Engineer)."),
        ("address - talent@bosch.com- We'd be happy to help", f"address - {EMAIL}- We'd be happy to help"),
        ("jane (at) example (dot) com and john[at]example.com", f"{EMAIL} and {EMAIL}"),
        ("Ring Kari p\N{LATIN SMALL LETTER A WITH RING ABOVE} 917 12 345 eller tlf. 22 33 44 55.",
         f"Ring Kari p\N{LATIN SMALL LETTER A WITH RING ABOVE} {PHONE} eller tlf. {PHONE}."),
        ("Call us at (555) 123-4567 or 555.123.4567.", f"Call us at {PHONE} or {PHONE}."),
        ("Mobile: 070-123 45 67, office 08-123 456 78", f"Mobile: {PHONE}, office {PHONE}"),
        ("Tel: 0049 30 12345678", f"Tel: {PHONE}"),
        ("Phone +44 20 7946 0958 / +1-202-555-0143", f"Phone {PHONE} / {PHONE}"),
        ("Kontakt: Ola Nordmann, mobil 98765432", f"Kontakt: Ola Nordmann, mobil {PHONE}"),
    ],
)
def test_redacts_emails_and_phones(text: str, expected: str) -> None:
    assert redact_text(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Salary: $120,000 - $150,000 per year. NOK 650 000 - 750 000.",
        "L\N{LATIN SMALL LETTER O WITH STROKE}nn: kr 650 000 - 750 000",
        "Founded in 2012. Worked 2019-2023. Deadline 17.07.2026 or 2026-10-11.",
        "Requisition ID 10012345, reference number 20261011, job code 4932739101.",
        "We offer a 401(k), 24/7 support and 100% remote work.",
        "Org.nr 912 345 678, Storgata 1, 0155 Oslo",
        "Team of 1 500 000 users and 10 000 000 downloads",
        "Version 2.0.1-1234567 released",
        "Write to us at our website",
    ],
)
def test_leaves_numbers_that_are_not_phones(text: str) -> None:
    assert redact_text(text) == text


def test_counts_redactions() -> None:
    stats = RedactionStats()
    redact_text("a@example.com, b@example.org, tel +47 22 33 44 55", stats)
    assert (stats.emails, stats.phones) == (2, 1)


def test_empty_input() -> None:
    assert redact_text("") == ""
    assert redact_text(None) is None
