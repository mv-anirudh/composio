import datetime as dt
import json
import threading
import time
from collections import Counter

from google import genai
from google.genai import types

from . import prompts
from .config import FALLBACK_MODELS, GUIDES_DIR, MODEL
from .crawl import crawl
from .store import slugify
from .validate import audit_evidence, check_console, check_guide, domain_of, response_schema


_used = threading.local()   # models that answered during this run


BUSY = ("503", "429", "500", "UNAVAILABLE", "RESOURCE_EXHAUSTED")


def ask(client, contents, config):
    """Call the main model. Free-tier models are often overloaded for a few seconds, so
    each model gets two tries, then the next model in the fallback list is used."""
    last = None
    for model in dict.fromkeys([MODEL, *FALLBACK_MODELS]):
        for wait in (4, 10):
            try:
                response = client.models.generate_content(model=model, contents=contents, config=config)
                _used.models = [*getattr(_used, "models", []), model]
                return response
            except Exception as error:
                if not any(code in str(error) for code in BUSY):
                    raise
                last = error
                time.sleep(wait)
    raise RuntimeError(f"Every model is busy or out of quota right now. Last error: {last}")


def _progress(stage, message):
    print(f"[{stage}] {message}", flush=True)


def find_doc_urls(client, provider):
    """Ask the model which official doc pages to read. The free tier has no search tool."""
    response = ask(client,
        contents=prompts.FIND_DOCS_PROMPT.format(provider=provider),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_json_schema={"type": "array", "items": {"type": "string"}},
            temperature=0,
        ),
    )
    urls = json.loads(response.text)
    return [u for u in urls if isinstance(u, str) and u.startswith("http")][:8]


def home_pages(urls):
    """Home pages worth trying. The model's remembered paths are often out of date,
    and many providers keep their docs on a developers./docs. sub-site."""
    hosts = {domain_of(u) for u in urls}
    for base in {".".join(h.split(".")[-2:]) for h in hosts}:
        hosts.update(f"{prefix}.{base}" for prefix in ("developers", "developer", "docs"))
    return [f"https://{h}/" for h in sorted(hosts)]


def research(client, provider, seed_urls, emit):
    """Crawl the docs, then answer the fixed questions from the pages we fetched.

    Returns the notes, a short list of the pages (url and site), and the full pages
    (with text) so the quotes in the guide can be checked against them later.
    """
    emit("research", f"Fetching {len(seed_urls)} starting pages, then following relevant links")
    pages, failed = crawl(seed_urls)
    emit("research", f"Read {len(pages)} pages" + (f" ({failed} could not be fetched)" if failed else ""))
    if not pages:
        raise RuntimeError("Could not read any documentation page. Try again with a docs URL.")

    page_text = "\n\n".join(f"=== PAGE: {p['url']}\n{p['text']}" for p in pages)
    response = ask(client,
        contents=(f"Provider: {provider}\n\n{page_text}\n\n"
                  f"Answer these questions:\n{prompts.RESEARCH_QUESTIONS}"),
        config=types.GenerateContentConfig(
            system_instruction=prompts.RESEARCH_SYSTEM.format(today=dt.date.today().isoformat()),
            temperature=0.2,
        ),
    )
    if not (response.text or "").strip():
        raise RuntimeError("Research came back empty. Check the API key and quota.")

    sources = [{"url": p["url"], "site": domain_of(p["url"])} for p in pages]
    return response.text, sources, pages


def write(client, provider, notes, sources, problems=None):
    """Turn the notes into a guide. Pass `problems` to ask for a corrected version."""
    sites = sorted({s["site"] for s in sources})
    prompt = (f"Provider: {provider}\n"
              f"Sites the research read: {', '.join(sites) or 'none'}\n\n"
              f"Research notes:\n{notes}")
    if problems:
        prompt += "\n\nYour last JSON failed these checks. Fix all of them:\n- " + "\n- ".join(problems[:30])

    # Slack has two tiers and a review program. GitHub has one tier, and a one-tier example
    # makes the model write one tier for everything.
    example = (GUIDES_DIR / "slack.json").read_text(encoding="utf-8")
    response = ask(client,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=prompts.WRITER_SYSTEM.format(
                today=dt.date.today().isoformat(), example=example),
            response_mime_type="application/json",
            response_json_schema=response_schema(),
            temperature=0.2,
        ),
    )
    return json.loads(response.text)


def generate_guide(provider, docs_url=None, emit=_progress):
    client = genai.Client()  # reads GEMINI_API_KEY from the environment
    _used.models = []

    guesses = find_doc_urls(client, provider)
    urls = list(dict.fromkeys(([docs_url] if docs_url else []) + guesses + home_pages(guesses)))
    notes, sources, pages = research(client, provider, urls, emit)

    emit("write", "Writing the guide")
    guide = write(client, provider, notes, sources)

    problems = check_guide(guide)
    if problems:
        emit("write", f"{len(problems)} problem(s) found, asking for a fix")
        guide = write(client, provider, notes, sources, problems)
        problems = check_guide(guide)
    if problems:  # never keep a guide that is still broken: the server would cache it for everyone
        raise RuntimeError("The guide did not pass the quality checks, so it was not saved. Try again, or add a docs URL.")

    emit("check", "Checking every quote against the pages the agent read")
    downgraded = audit_evidence(guide, pages)
    dropped = check_console(guide)

    guide["generated_by"] = "agent"
    guide["last_verified"] = dt.date.today().isoformat()
    guide["app"].setdefault("slug", slugify(provider))
    guide["generation"] = {
        "model": ", ".join(dict.fromkeys(_used.models)) or MODEL,
        "sources_read": sources,
        "downgraded_claims": downgraded,
        "dropped": dropped,
    }

    counts = Counter(e["status"] for e in guide["evidence"])
    emit("done", f"Evidence {dict(counts)}; {len(downgraded)} downgraded")
    return guide
