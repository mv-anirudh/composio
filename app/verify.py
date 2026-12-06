"""Re-check the guides against their sources.

    python -m app.verify            # every guide
    python -m app.verify zoom slack # chosen guides

For each "sourced" claim it fetches the cited page again and reports one of:
  confirmed  the exact quote is still on the page (generated guides)
  link ok    the page loads, but the guide has no quote to compare (hand-written guides)
  changed    the page loads but the quote is gone: the provider may have changed the docs
  broken     the page could not be read

It cannot tell whether the docs are right, or whether the steps work. That needs a real
setup attempt (see docs/findings.md). Writes the table to docs/verification.md.
"""
import datetime as dt
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor

from .config import GENERATED_DIR, GUIDES_DIR, ROOT
from .crawl import fetch
from .validate import normalize

URL = re.compile(r"https?://[^\s;,)\"']+")
BIG = 200_000  # read the whole page, not the 20,000 characters the generator keeps


def guide_files(slugs):
    folders = (GUIDES_DIR, GENERATED_DIR)
    files = [p for f in folders if f.exists() for p in sorted(f.glob("*.json")) if p.name != "guide.schema.json"]
    return [p for p in files if not slugs or p.stem in slugs]


def check_claim(entry, cache):
    """Return (result, url) for one evidence entry, or None when it has no web source."""
    if entry.get("status") != "sourced":
        return None
    urls = URL.findall(entry.get("source", ""))
    if not urls:
        return None
    url = urls[0]
    if url not in cache:
        cache[url] = fetch(url, max_chars=BIG)
    page = cache[url]
    if page is None:
        return "broken", url
    quote = normalize(entry.get("quote", ""))
    if not quote:
        return "link ok", url
    return ("confirmed" if quote in normalize(page["text"]) else "changed"), url


def run(slugs=()):
    rows, cache = [], {}
    files = guide_files(slugs)
    # fetch every distinct page once, in parallel
    urls = {u for p in files for e in json.loads(p.read_text(encoding="utf-8"))["evidence"]
            if e.get("status") == "sourced" for u in URL.findall(e.get("source", ""))[:1]}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for url, page in zip(sorted(urls), pool.map(lambda u: fetch(u, max_chars=BIG), sorted(urls))):
            cache[url] = page

    for path in files:
        guide = json.loads(path.read_text(encoding="utf-8"))
        tally = {"confirmed": 0, "link ok": 0, "changed": 0, "broken": 0}
        problems = []
        for entry in guide["evidence"]:
            result = check_claim(entry, cache)
            if result:
                tally[result[0]] += 1
                if result[0] in ("changed", "broken"):
                    problems.append(f"{entry['id']} ({result[0]}): {result[1]}")
        rows.append((path.stem, guide.get("generated_by", "curated"), guide["last_verified"], tally, problems))
    return rows


def render(rows):
    lines = [
        "# Source re-check",
        "",
        f"Run on {dt.date.today().isoformat()} with `python -m app.verify`.",
        "",
        "Each sourced claim's page is fetched again. **confirmed**: the exact quote is on the page. "
        "**link ok**: the page loads but the guide keeps no quote to compare. "
        "**changed**: the page loads but the quote is gone. **broken**: the page could not be read.",
        "",
        "This shows that a guide still matches its sources. It does not show that the docs are right or that "
        "the steps work. See `findings.md` for the hands-on tests.",
        "",
        "| Guide | Kind | Last verified | Confirmed | Link ok | Changed | Broken |",
        "|---|---|---|---|---|---|---|",
    ]
    for slug, kind, verified, t, _ in rows:
        lines.append(f"| {slug} | {kind} | {verified} | {t['confirmed']} | {t['link ok']} | {t['changed']} | {t['broken']} |")
    flagged = [(slug, p) for slug, _, _, _, problems in rows for p in problems]
    if flagged:
        lines += ["", "## Needs a look", ""] + [f"- **{slug}**: {p}" for slug, p in flagged]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    rows = run(set(sys.argv[1:]))
    report = render(rows)
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "verification.md").write_text(report, encoding="utf-8")
    print(report)
