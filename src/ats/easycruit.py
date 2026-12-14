"""EasyCruit (Visma) XML export: https://{company}.easycruit.com/export/xml/vacancy/list.xml.

The list has no description; with a description format other than "none" each kept vacancy is fetched
from /export/xml/vacancy/{id}.xml. Contact persons in that file are never read.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import AsyncIterator

from ..countries import country_code_from_name
from ..http_client import NotFoundError
from ..models import BoardNotFoundError, JobDraft, ScrapeError, Target
from ..normalize import clean_str, normalize_employment_type, parse_datetime, unique
from .base import AtsAdapter, FetchContext, child_text, parse_xml

LIST_URL = "https://{company}.easycruit.com/export/xml/vacancy/list.xml"
DETAIL_URL = "https://{company}.easycruit.com/export/xml/vacancy/{vacancy_id}.xml"


def _version(vacancy: ET.Element) -> ET.Element | None:
    return vacancy.find("Versions/Version")


def parse_list(content: bytes | str, target: Target) -> list[JobDraft]:
    root = parse_xml(content, "EasyCruit export")
    if root.tag != "VacancyList":
        raise ScrapeError("unexpected EasyCruit response (not a VacancyList)")
    drafts: list[JobDraft] = []
    for vacancy in root.findall("Vacancy"):
        vacancy_id = clean_str(vacancy.get("id"))
        version = _version(vacancy)
        title = clean_str(child_text(version, "Title"))
        if not vacancy_id or version is None or not title:
            continue
        country_el = version.find("Region/Country")
        country = clean_str(country_el.get("name")) if country_el is not None else None
        county = clean_str(child_text(country_el, "County")) if country_el is not None else None
        location = clean_str(child_text(version, "Location"))
        categories = {item.get("type"): item.get("id") for item in version.findall("Categories/Item")}
        department = vacancy.find("Departments/Department")
        vacancy_url = clean_str(child_text(department, "VacancyURL"))
        # "Port Coquitlam, BC" already names its region, so the county is only added to bare city names.
        parts = [location, country] if location and "," in location else [location, county, country]
        place = ", ".join(unique(parts)) or None
        drafts.append(
            JobDraft(
                native_id=vacancy_id,
                title=title,
                company_name=clean_str(child_text(version, "AlternativeCompanyName")),
                department=clean_str(child_text(department, "Name")),
                location=place,
                locations=[place] if place else [],
                country_codes=[c for c in [country_code_from_name(country)] if c],
                location_hints=unique([location, county, country]),
                employment_type=normalize_employment_type(categories.get("extent"), categories.get("duration")),
                posted_at=parse_datetime(vacancy.get("date_start")),
                updated_at=parse_datetime(vacancy.get("date_modified")),
                job_url=vacancy_url,
                apply_url=clean_str(child_text(department, "ApplicationURL")) or vacancy_url,
                detail_ref=DETAIL_URL.format(company=target.slug, vacancy_id=vacancy_id),
            )
        )
    return drafts


def parse_detail_description(content: bytes | str) -> str | None:
    root = parse_xml(content, "EasyCruit vacancy")
    version = root.find("Versions/Version")
    return child_text(version, "Description")


class EasyCruitAdapter(AtsAdapter):
    name = "easycruit"
    needs_detail = True

    def board_url(self, target: Target) -> str:
        return f"https://{target.slug}.easycruit.com/"

    async def iter_pages(self, target: Target, ctx: FetchContext) -> AsyncIterator[list[JobDraft]]:
        try:
            response = await ctx.http.get(LIST_URL.format(company=target.slug), accept="application/xml, text/xml;q=0.9, */*;q=0.5")
        except NotFoundError as exc:
            raise BoardNotFoundError(f"EasyCruit site '{target.slug}' not found (HTTP 404)") from exc
        yield parse_list(response.content, target)

    async def enrich(self, draft: JobDraft, target: Target, ctx: FetchContext) -> None:
        if not draft.detail_ref:
            return
        try:
            response = await ctx.http.get(str(draft.detail_ref), accept="application/xml, text/xml;q=0.9, */*;q=0.5")
        except NotFoundError:
            return
        draft.description_html = parse_detail_description(response.content)
