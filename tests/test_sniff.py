from src.detect import discover_boards, find_careers_link, sniff_html
from tests.support import Router, fixture_bytes, make_http


def page(name: str) -> str:
    return fixture_bytes(name).decode("utf-8")


def test_finds_greenhouse_embed_script() -> None:
    targets = sniff_html(page("page_greenhouse_embed.html"), "https://acme.example/careers")
    assert [t.label for t in targets] == ["greenhouse/acme"]  # 'Powered by Greenhouse' link is ignored


def test_finds_teamtailor_on_custom_domain() -> None:
    targets = sniff_html(page("page_teamtailor_custom.html"), "https://jobs.acme-example.com/")
    assert [(t.ats, t.slug) for t in targets] == [("teamtailor", "jobs.acme-example.com")]


def test_finds_json_escaped_urls() -> None:
    targets = sniff_html(page("page_careers_json_escaped.html"), "https://acme.example/careers")
    assert [t.label for t in targets] == ["lever/acme-labs"]


def test_ranks_most_referenced_board_first() -> None:
    targets = sniff_html(page("page_multiple_boards.html"), "https://acme.example/careers")
    assert [t.label for t in targets] == ["ashby/acme", "lever/sister-co"]


def test_no_board_found() -> None:
    assert sniff_html(page("page_no_board.html"), "https://acme.example/") == []


def test_finds_same_site_careers_link() -> None:
    link = find_careers_link(page("page_home_with_careers_link.html"), "https://www.acme-example.com/")
    assert link == "https://careers.acme-example.com/open-positions"


async def test_discover_follows_one_careers_link() -> None:
    router = Router()
    router.add(r"^https://www\.acme-example\.com/$", (200, fixture_bytes("page_home_with_careers_link.html"), {"content-type": "text/html"}))
    router.add(r"careers\.acme-example\.com/open-positions$", (200, fixture_bytes("page_greenhouse_embed.html"), {"content-type": "text/html"}))
    async with make_http(router) as http:
        result = await discover_boards("https://www.acme-example.com/", http)
    assert [t.label for t in result.targets] == ["greenhouse/acme"]
    assert result.targets[0].source_url == "https://www.acme-example.com/"
    assert result.pages_fetched == 2


async def test_discover_follows_redirect_to_board() -> None:
    def redirect(request):
        import httpx

        return httpx.Response(302, headers={"location": "https://jobs.lever.co/acme"})

    router = Router()
    router.add(r"acme\.example/careers$", redirect)
    router.add(r"jobs\.lever\.co/acme$", (200, b"<html></html>", {"content-type": "text/html"}))
    async with make_http(router) as http:
        result = await discover_boards("https://acme.example/careers", http)
    assert [t.label for t in result.targets] == ["lever/acme"]


async def test_discover_reports_why_nothing_was_found() -> None:
    router = Router()
    router.add(r"acme\.example/$", (200, fixture_bytes("page_no_board.html"), {"content-type": "text/html"}))
    async with make_http(router) as http:
        result = await discover_boards("https://acme.example/", http)
    assert result.targets == []
    assert "no supported job board" in (result.error or "")
    assert result.pages_fetched == 1  # no careers-like link, so no second request


async def test_discover_handles_unreachable_site() -> None:
    router = Router()
    router.add(r"acme\.example", 403)
    async with make_http(router, max_retries=0) as http:
        result = await discover_boards("https://acme.example/", http)
    assert result.targets == []
    assert "HTTP 403" in (result.error or "")
