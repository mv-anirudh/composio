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


def audit_evidence(guide: dict, domains_read: set[str]) -> list[str]:
    """Downgrade claims the agent can't back up, and return a note for each change.

    The agent never runs tests, so "tested" is never allowed. A "sourced" claim
    stands only if its URL is on a site the research step actually read.
    """
    notes = []
    for entry in guide.get("evidence", []):
        if entry.get("status") == "tested":
            entry["status"] = "unverified"
            notes.append(f"{entry['id']}: the agent ran no test")

        elif entry.get("status") == "sourced":
            urls = re.findall(r"https?://[^\s;,)\"']+", entry.get("source", ""))
            read = any(domain_of(u) == d or domain_of(u).endswith("." + d)
                       for u in urls for d in domains_read)
            if not read:
                entry["status"] = "unverified"
                notes.append(f"{entry['id']}: cited page was not among the pages read")
    return notes
