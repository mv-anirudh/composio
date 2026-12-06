import json

import pytest

from app.config import GUIDES_DIR
from app.store import slugify
from app.validate import audit_evidence, check_guide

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


def test_sourced_claim_needs_a_page_that_was_read():
    guide = load("slack")
    assert audit_evidence(guide, {"docs.slack.dev"}) == []
    assert len(audit_evidence(load("slack"), set())) > 0


def test_agent_can_never_claim_tested():
    guide = {"evidence": [{"id": "x", "claim": "c", "status": "tested", "source": "s"}]}
    audit_evidence(guide, set())
    assert guide["evidence"][0]["status"] == "unverified"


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


def test_visitor_limit_stops_after_three_guides():
    import pytest
    from fastapi import HTTPException
    from app import server
    server.recent.clear()
    for _ in range(server.PER_VISITOR):
        server.take_slot("203.0.113.9")
    with pytest.raises(HTTPException):
        server.take_slot("203.0.113.9")
    server.recent.clear()
    server.today["count"] = 0
