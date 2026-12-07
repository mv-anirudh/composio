"""Web server: guide library, guide pages, and live generation with progress."""
import asyncio
import ipaddress
import json
import os
import socket
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .agent import generate_guide
from .config import ROOT
from .store import list_guides, load_guide, save_guide, slugify

# 0 means no limit. Set these on the host to protect a free API key.
DAILY_LIMIT = int(os.environ.get("DAILY_LIMIT", "0"))         # new guides per day, all visitors
PER_VISITOR = int(os.environ.get("PER_VISITOR_PER_HOUR", "0"))
ACCESS_CODE = os.environ.get("ACCESS_CODE", "")               # empty means open

app = FastAPI(title="OAuth setup guides")
recent = defaultdict(deque)   # ip -> timestamps of generations
today = {"day": "", "count": 0}
jobs = {}                     # slug -> events of a guide being generated right now
lock = threading.Lock()


def client_ip(request: Request) -> str:
    """The visitor's address. Behind a host's proxy (Render, Railway) request.client is the
    proxy itself, so every visitor would share one limit. The proxy puts the real address
    first in X-Forwarded-For."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def check_docs_url(url: str) -> None:
    """Refuse URLs that point at this machine or a private network."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(400, "The docs URL must start with http:// or https://")
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, None)}
    except socket.gaierror:
        raise HTTPException(400, "Could not find that website")
    if any(not ipaddress.ip_address(a).is_global for a in addresses):
        raise HTTPException(400, "That address is not a public website")


def take_slot(ip: str) -> None:
    """Count one generation against the visitor and daily limits, or refuse."""
    now = time.time()
    day = time.strftime("%Y-%m-%d")
    with lock:
        if today["day"] != day:
            today.update(day=day, count=0)
        if DAILY_LIMIT and today["count"] >= DAILY_LIMIT:
            raise HTTPException(429, "Today's limit for new guides is used up. Try again tomorrow, or open an existing guide.")
        hits = recent[ip]
        while hits and now - hits[0] > 3600:
            hits.popleft()
        if PER_VISITOR and len(hits) >= PER_VISITOR:
            raise HTTPException(429, f"You can generate {PER_VISITOR} guides an hour. Try again later.")
        hits.append(now)
        today["count"] += 1


@app.get("/api/guides")
def guides():
    return list_guides()


@app.get("/api/guides/{slug}")
def guide(slug: str):
    found = load_guide(slug)
    if not found:
        raise HTTPException(404, "No guide with that name")
    return found


@app.get("/api/generate")
async def generate(request: Request, name: str, docs_url: str = "", code: str = "", refresh: bool = False):
    name, docs_url = name.strip(), docs_url.strip()
    if not 2 <= len(name) <= 80:
        raise HTTPException(400, "Enter an app name or website (2 to 80 characters)")
    if ACCESS_CODE and code != ACCESS_CODE:
        raise HTTPException(403, "Wrong access code")
    if docs_url:
        check_docs_url(docs_url)

    slug = slugify(name)
    existing = load_guide(slug)
    # Hand-written guides are never regenerated. A generated one is only redone on request.
    if existing and not (refresh and existing.get("generated_by") == "agent"):
        return StreamingResponse(iter([sse("done", {"slug": slug, "cached": True})]),
                                 media_type="text/event-stream")

    with lock:   # check and claim in one step, so two visitors can't both start the same guide
        job = jobs.get(slug)
        starting = job is None
        if starting:
            job = jobs[slug] = {"events": [], "finished": False}
    if starting:
        try:
            take_slot(client_ip(request))
        except HTTPException:
            with lock:
                jobs.pop(slug, None)
            raise
        threading.Thread(target=run_job, args=(slug, name, docs_url, job), daemon=True).start()

    return StreamingResponse(follow(job), media_type="text/event-stream")


def run_job(slug, name, docs_url, job):
    """Generate one guide in a background thread, recording events for anyone watching."""
    def add(event, data):
        job["events"].append((event, data))

    try:
        result = generate_guide(name, docs_url or None, emit=lambda stage, message: add("progress", {"stage": stage, "message": message}))
        path = save_guide(result)
        add("done", {"slug": path.stem, "cached": False})
    except Exception as error:
        add("failed", {"message": friendly(error)})
    finally:
        job["finished"] = True
        with lock:
            jobs.pop(slug, None)


async def follow(job):
    """Stream a job's events from the start. A second visitor asking for the same guide
    joins the running job and sees the same progress."""
    sent = 0
    while True:
        while sent < len(job["events"]):
            event, data = job["events"][sent]
            sent += 1
            yield sse(event, data)
            if event in ("done", "failed"):
                return
        if job["finished"]:
            return
        await asyncio.sleep(0.5)


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def friendly(error: Exception) -> str:
    text = str(error)
    if "Every model is busy" in text or any(code in text for code in ("429", "503", "RESOURCE_EXHAUSTED", "UNAVAILABLE")):
        return "The model is rate limited right now. Try again in a minute."
    if "Could not read any documentation" in text or "quality checks" in text:
        return text
    return "Something went wrong while generating the guide. Try again, or add a docs URL."


@app.exception_handler(HTTPException)
async def http_error(request, error):
    return JSONResponse({"error": error.detail}, status_code=error.status_code)


@app.api_route("/", methods=["GET", "HEAD"])
def index():
    return FileResponse(ROOT / "web" / "index.html")


app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")
