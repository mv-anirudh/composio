import json

import pytest

from app.config import GUIDES_DIR
from app.store import slugify
from app.validate import audit_evidence, check_guide, find_quote

GUIDE_FILES = sorted(p for p in GUIDES_DIR.glob("*.json") if p.name != "guide.schema.json")


def load(name):
    return json.loads((GUIDES_DIR / f"{name}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", GUIDE_FILES, ids=lambda p: p.stem)
def test_curated_guides_pass_the_checks(path):
    assert check_guide(json.loads(path.read_text(encoding="utf-8"))) == []


def test_bad_difficulty_is_caught():
    guide = load("slack")
    guide["tiers"][0]["difficulty"] = "easy"
    assert any("difficulty" in p for p in check_guide(guide))


def test_missing_evidence_is_caught():
    guide = load("slack")
    guide["evidence"] = [e for e in guide["evidence"] if e["id"] != "s1"]
    assert any("'s1'" in p for p in check_guide(guide))


PAGES = [{"url": "https://docs.example.com/tokens", "text": "Access tokens last 60 days.\nRefresh tokens are valid for a year."}]


def test_sourced_claim_needs_its_quote_on_a_page_that_was_read():
    guide = {"evidence": [
        # right quote, wrong link: stays sourced and the link is corrected
        {"id": "a", "claim": "c", "status": "sourced", "source": "https://wrong.example.org", "quote": "access TOKENS last  60 days."},
        {"id": "b", "claim": "c", "status": "sourced", "source": "https://docs.example.com/tokens", "quote": "Tokens never expire at all."},
        {"id": "c", "claim": "c", "status": "sourced", "source": "https://docs.example.com/tokens"},
        {"id": "d", "claim": "c", "status": "sourced", "source": "https://docs.example.com/tokens", "quote": "60 days"},
    ]}
    notes = audit_evidence(guide, PAGES)
    status = {e["id"]: e["status"] for e in guide["evidence"]}
    assert status == {"a": "sourced", "b": "unverified", "c": "unverified", "d": "unverified"}
    assert guide["evidence"][0]["source"] == "https://docs.example.com/tokens"
    assert len(notes) == 3


def test_quote_matches_across_link_and_code_breaks():
    from app.crawl import _PageParser
    parser = _PageParser()
    parser.feed('<p>Send the code to Notion&#8217;s token endpoint: <a href="x">https://api.notion.com/v1/oauth/token</a>. '
                'Then create a <a href="y">public integration</a>.</p>')
    pages = [{"url": "https://docs.example.com/a", "text": "\n".join(parser.text)}]
    assert find_quote("Send the code to Notion’s token endpoint: https://api.notion.com/v1/oauth/token.", pages)
    assert find_quote("Then create a public integration.", pages)


def test_agent_can_never_claim_tested():
    guide = {"evidence": [{"id": "x", "claim": "c", "status": "tested", "source": "s"}]}
    audit_evidence(guide, [])
    assert guide["evidence"][0]["status"] == "unverified"


def test_console_link_must_be_on_the_providers_own_site():
    from app.validate import check_console
    wrong = {"app": {"name": "LinkedIn", "website": "https://www.linkedin.com", "developer_console": "https://developer.microsoft.com/"}}
    assert check_console(wrong) and "developer_console" not in wrong["app"]
    right = {"app": {"name": "LinkedIn", "website": "https://www.linkedin.com", "developer_console": "https://www.linkedin.com/developers/"}}
    assert check_console(right) == [] and right["app"]["developer_console"]
    google = {"app": {"name": "Google (Workspace APIs)", "website": "https://google.com", "developer_console": "https://console.cloud.google.com/"}}
    assert check_console(google) == []


def test_slugify():
    assert slugify("Zoom") == "zoom"
    assert slugify("https://www.notion.so") == "notion-so"


def test_response_schema_keeps_field_names_like_title():
    from app.validate import response_schema
    step = response_schema()["properties"]["tiers"]["items"]["properties"]["phases"]["properties"]["develop"]["items"]
    assert "title" in step["properties"]
    assert "$ref" not in str(response_schema())


def test_crawler_prefers_oauth_pages():
    from app.crawl import _score
    assert _score("https://x.com/docs/oauth/scopes") > _score("https://x.com/blog/news")


def test_home_pages_include_docs_subsites():
    from app.agent import home_pages
    assert "https://developers.zoom.us/" in home_pages(["https://marketplace.zoom.us/docs/guides"])


def test_private_docs_urls_are_refused():
    import pytest
    from fastapi import HTTPException
    from app.server import check_docs_url
    for url in ("http://127.0.0.1/", "http://localhost:8000/", "file:///etc/passwd", "ftp://example.com"):
        with pytest.raises(HTTPException):
            check_docs_url(url)


def test_visitor_address_comes_from_the_proxy_header():
    from starlette.requests import Request
    from app.server import client_ip
    scope = {"type": "http", "client": ("10.0.0.1", 1234),
             "headers": [(b"x-forwarded-for", b"203.0.113.7, 10.0.0.1")]}
    assert client_ip(Request(scope)) == "203.0.113.7"
    assert client_ip(Request({"type": "http", "client": ("198.51.100.2", 1), "headers": []})) == "198.51.100.2"


def test_same_guide_cannot_be_started_twice():
    import pytest
    from fastapi import HTTPException
    from starlette.requests import Request
    import asyncio
    from app import server
    server.running.add("lockedapp")
    request = Request({"type": "http", "client": ("203.0.113.5", 1), "headers": []})
    try:
        with pytest.raises(HTTPException) as caught:
            asyncio.run(server.generate(request, name="lockedapp"))
        assert caught.value.status_code == 409
    finally:
        server.running.discard("lockedapp")


def test_visitor_limit_stops_after_three_guides():
    import pytest
    from fastapi import HTTPException
    from app import server
    server.recent.clear()
    server.PER_VISITOR = 3
    for _ in range(server.PER_VISITOR):
        server.take_slot("203.0.113.9")
    with pytest.raises(HTTPException):
        server.take_slot("203.0.113.9")
    server.recent.clear()
    server.PER_VISITOR = 0
    server.today["count"] = 0
