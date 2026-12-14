"""Remove e-mail addresses and phone numbers from job descriptions (input option ``redactContacts``).

The phone rules are deliberately conservative: a number is only treated as a phone number when it is
written in an international format (+47 ..., 0047 ...), a US format ((555) 123-4567), a Nordic grouped
format (22 33 44 55, 917 12 345, 070-123 45 67) or appears right after a phone keyword (tel, phone, mobil,
ring ...). Salaries, years, dates, IDs and percentages are left alone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

EMAIL_PLACEHOLDER = "[email redacted]"
PHONE_PLACEHOLDER = "[phone redacted]"

_EMAIL = re.compile(
    r"(?<![\w.+])[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,24}(?!\w|-\w)"
)
# "jane.doe [at] example [dot] com", "jane(at)example.com"
_OBFUSCATED_EMAIL = re.compile(
    r"\b[A-Za-z0-9][A-Za-z0-9._%+-]*\s*(?:\[\s*at\s*\]|\(\s*at\s*\)|\{\s*at\s*\}|\s@\s)\s*[A-Za-z0-9-]+"
    r"(?:\s*(?:\[\s*dot\s*\]|\(\s*dot\s*\)|\{\s*dot\s*\}|\.)\s*[A-Za-z0-9-]+)+",
    re.IGNORECASE,
)

# Digit runs with typical separators; validated by _looks_like_phone.
_PHONE_CANDIDATE = re.compile(r"(?<![\w/.,+-])(?:\+|00)?\(?\d[\d \t().\-/]{5,22}\d(?![\w/-])")
_PHONE_KEYWORD = re.compile(
    r"(?:\b(?:tel|tlf|telefon\w*|telephone|phone|ph|mobil\w*|mobile|mob|cell\w*|call|ring|ringe|kontakt\w*|"
    r"contact|whatsapp|fax|sms|tfn)\b\.?|\N{BLACK TELEPHONE}|\N{TELEPHONE LOCATION SIGN})\s*[:.\-]?\s*(?:\w+\s+){0,3}$",
    re.IGNORECASE,
)
_US_FORMAT = re.compile(r"\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}")
_NORDIC_FORMAT = re.compile(
    r"\d{2} \d{2} \d{2} \d{2}"  # 22 33 44 55 (NO/DK)
    r"|\d{3} \d{2} \d{3}"  # 917 12 345 (NO mobile)
    r"|0\d{1,3}[- ]\d{2,3}(?: \d{2,3}){1,3}"  # 070-123 45 67, 08-123 456 78, 031-12 34 56 (SE)
)
_DATE_LIKE = re.compile(r"\d{1,4}[./-]\d{1,2}[./-]\d{1,4}")
_YEAR_RANGE = re.compile(r"(?:19|20)\d{2}\s*[-/]\s*(?:19|20)\d{2}")
_MONEY_CONTEXT = re.compile(
    r"(?:[$\N{EURO SIGN}\N{POUND SIGN}]|\b(?:kr|nok|sek|dkk|eur|usd|gbp|chf|pln|isk|salary|l[oø]nn|l[oö]n|gehalt|"
    r"compensation|pay|wage|bonus)\b)",
    re.IGNORECASE,
)


@dataclass
class RedactionStats:
    emails: int = 0
    phones: int = 0


def _looks_like_phone(candidate: str, before: str, after: str) -> bool:
    digits = re.sub(r"\D", "", candidate)
    if not 7 <= len(digits) <= 15:
        return False
    stripped = candidate.strip()
    if stripped.startswith("+"):
        return len(digits) >= 8
    if stripped.startswith("00") and 10 <= len(digits) <= 15:
        return True
    if _YEAR_RANGE.fullmatch(stripped) or _DATE_LIKE.fullmatch(stripped):
        return False
    if _MONEY_CONTEXT.search(before[-15:]) or _MONEY_CONTEXT.search(after[:15]):
        return False
    if _US_FORMAT.fullmatch(stripped) or _NORDIC_FORMAT.fullmatch(stripped):
        return True
    return len(digits) >= 8 and bool(_PHONE_KEYWORD.search(before[-40:]))


def redact_text(text: str | None, stats: RedactionStats | None = None) -> str | None:
    """Replace e-mail addresses and phone numbers in plain text (or in a single HTML text node)."""
    if not text:
        return text

    def _email(match: re.Match[str]) -> str:
        if stats:
            stats.emails += 1
        return EMAIL_PLACEHOLDER

    text = _EMAIL.sub(_email, text)
    text = _OBFUSCATED_EMAIL.sub(_email, text)

    out: list[str] = []
    last = 0
    for match in _PHONE_CANDIDATE.finditer(text):
        candidate = match.group(0)
        # Trim a trailing ')' or '(' that belongs to the surrounding sentence.
        while candidate and candidate[-1] in "(-/ ":
            candidate = candidate[:-1]
        if candidate.endswith(")") and candidate.count("(") < candidate.count(")"):
            candidate = candidate[:-1]
        start, end = match.start(), match.start() + len(candidate)
        if _looks_like_phone(candidate, text[max(0, start - 60):start], text[end:end + 20]):
            out.append(text[last:start])
            out.append(PHONE_PLACEHOLDER)
            last = end
            if stats:
                stats.phones += 1
    out.append(text[last:])
    return "".join(out)
