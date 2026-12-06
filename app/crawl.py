"""Fetch documentation pages ourselves. The free Gemini tier has no search tool."""
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlparse

KEYWORDS = ("oauth", "auth", "scope", "permission", "redirect", "token", "marketplace", "review",
            "publish", "distribut", "install", "verif", "security", "rate-limit", "submission",
            "approval", "consent", "app-store", "listing")
MAX_CHARS = 20_000  # per page, to keep the prompt a sensible size


class _PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text, self.links, self._skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self._skip += 1
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.text.append(data.strip())


def fetch(url: str, max_chars: int = MAX_CHARS) -> dict | None:
    """Return {"url", "text", "links"} for an HTML page, or None if it can't be read."""
    request = urllib.request.Request(url, headers={"User-Agent": "oauth-guide-bot/0.1"})
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            if "html" not in response.headers.get("Content-Type", ""):
                return None
            html = response.read(2_000_000).decode("utf-8", errors="replace")
            final_url = response.geturl()
    except Exception:
        return None

    parser = _PageParser()
    parser.feed(html)
    text = "\n".join(parser.text)
    if len(text) < 300:  # almost nothing rendered, probably a JavaScript-only page
        return None
    links = [urldefrag(urljoin(final_url, h))[0] for h in parser.links]
    return {"url": final_url, "text": text[:max_chars], "links": links}


def _base_domain(url: str) -> str:
    return ".".join(urlparse(url).netloc.split(".")[-2:])


def _score(url: str) -> int:
    path = urlparse(url).path.lower()
    return sum(word in path for word in KEYWORDS)


def crawl(seeds: list[str], limit: int = 10, hops: int = 2) -> tuple[list[dict], int]:
    """Read the seed pages, then follow the most relevant same-site links for a few hops.

    Seeds can be wrong (a model remembers old URLs), so links found on pages that
    did load are what we really rely on. Returns the pages and the number of failed fetches.
    """
    pages, failed, seen = [], 0, set(seeds)

    def read(urls):
        nonlocal failed
        with ThreadPoolExecutor(max_workers=8) as pool:
            got = []
            for page in pool.map(fetch, urls):
                if page and page["url"] in {q["url"] for q in pages}:
                    continue  # a redirect landed on a page we already have
                if page and len(pages) < limit:
                    pages.append(page)
                    got.append(page)
                elif not page:
                    failed += 1
        return got

    latest = read(seeds)
    for _ in range(hops):
        sites = {_base_domain(p["url"]) for p in pages}
        candidates = {}
        for page in latest:
            for link in page["links"]:
                if link not in seen and urlparse(link).scheme in ("http", "https") \
                        and _base_domain(link) in sites and _score(link) > 0:
                    candidates[link] = _score(link)
        ranked = sorted(candidates, key=candidates.get, reverse=True)[:limit]
        seen.update(ranked)
        if not ranked or len(pages) >= limit:
            break
        latest = read(ranked)
    return pages, failed
