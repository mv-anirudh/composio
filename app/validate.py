import copy
import json
import re
from urllib.parse import urlparse

import jsonschema

from .config import SCHEMA_PATH

SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def response_schema() -> dict:
    """The guide schema with $ref/$defs inlined, which is the form Gemini accepts."""
    defs = SCHEMA.get("$defs", {})

    def inline(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return inline(copy.deepcopy(defs[node["$ref"].split("/")[-1]]))
            skip = ("$schema", "$defs", "format", "title")
            out = {}
            for key, value in node.items():
                if key in skip and not isinstance(value, dict):
                    continue
                # inside "properties", the keys are field names (like "title"), not schema keywords
                out[key] = {name: inline(sub) for name, sub in value.items()} if key == "properties" else inline(value)
            return out
        if isinstance(node, list):
            return [inline(item) for item in node]
        return node

    return inline(SCHEMA)


def _used_evidence_ids(node) -> set[str]:
    ids = set()
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "evidence" and isinstance(value, list) and all(isinstance(v, str) for v in value):
                ids.update(value)
            else:
                ids |= _used_evidence_ids(value)
    elif isinstance(node, list):
        for item in node:
            ids |= _used_evidence_ids(item)
    return ids


def check_guide(guide: dict) -> list[str]:
    """Schema errors, plus evidence ids that a step uses but nobody defined."""
    problems = []
    for err in jsonschema.Draft202012Validator(SCHEMA).iter_errors(guide):
        where = "/".join(str(p) for p in err.path) or "(root)"
        problems.append(f"{where}: {err.message}")

    defined = {e.get("id") for e in guide.get("evidence", []) if isinstance(e, dict)}
    for missing in sorted(_used_evidence_ids(guide) - defined):
        problems.append(f"evidence id '{missing}' is used but not defined")
    return problems


def domain_of(url: str) -> str:
    host = urlparse(url if "://" in url else "https://" + url).netloc.lower()
    return host.removeprefix("www.")


MIN_QUOTE = 12  # characters; shorter quotes match too easily to prove anything


def normalize(text: str) -> str:
    """Lower case, straight quotes and no whitespace at all.

    The crawler puts a line break around every link and code span, so a real sentence can
    read "...token<newline>. Notion responds". Dropping whitespace on both sides lets a
    quote match anyway.
    """
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return "".join(text.lower().split())


def find_quote(quote: str, pages: list[dict]) -> str | None:
    """URL of the first page whose text contains the quote, or None."""
    wanted = normalize(quote or "")
    if len(wanted) < MIN_QUOTE:
        return None
    return next((p["url"] for p in pages if wanted in normalize(p["text"])), None)


def audit_evidence(guide: dict, pages: list[dict]) -> list[str]:
    """Downgrade claims the agent can't back up, and return a note for each change.

    The agent never runs tests, so "tested" is never allowed. A "sourced" claim
    stands only if its exact quote is on one of the pages the agent read. The
    source link is then set to the page that really contains the quote.
    """
    notes = []
    for entry in guide.get("evidence", []):
        if entry.get("status") == "tested":
            entry["status"] = "unverified"
            notes.append(f"{entry['id']}: the agent ran no test")

        elif entry.get("status") == "sourced":
            found = find_quote(entry.get("quote", ""), pages)
            if found:
                entry["source"] = found
            else:
                entry["status"] = "unverified"
                entry["note"] = "The quote was not found on any page the agent read."
                notes.append(f"{entry['id']}: quote not found on any page read")
    return notes


def _site_label(url: str) -> str:
    """'www.linkedin.com' -> 'linkedin'."""
    parts = domain_of(url).split(":")[0].split(".")
    return parts[-2] if len(parts) >= 2 else parts[0]


def check_console(guide: dict) -> list[str]:
    """Drop a developer-console link that is not on the provider's own site.

    Docs are sometimes hosted elsewhere (LinkedIn's are on learn.microsoft.com), so a
    link picked up from the docs site can point at the wrong company.
    """
    app = guide.get("app", {})
    url = (app.get("developer_console") or "").strip()
    if not url:
        return []
    name = re.sub(r"[^a-z0-9]", "", app.get("name", "").lower())
    owners = {_site_label(app["website"])} if app.get("website") else set()
    label = _site_label(url)
    if url.startswith(("http://", "https://")) and (label in owners or (name and name.startswith(label))):
        return []
    del app["developer_console"]
    return [f"developer console link removed: {url} is not on the provider's own site"]
