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

DAILY_LIMIT = int(os.environ.get("DAILY_LIMIT", "20"))        # new guides per day, all visitors
PER_VISITOR = int(os.environ.get("PER_VISITOR_PER_HOUR", "3"))
ACCESS_CODE = os.environ.get("ACCESS_CODE", "")               # empty means open

app = FastAPI(title="OAuth setup guides")
recent = defaultdict(deque)   # ip -> timestamps of generations
today = {"day": "", "count": 0}
lock = threading.Lock()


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
        if today["count"] >= DAILY_LIMIT:
            raise HTTPException(429, "Today's limit for new guides is used up. Try again tomorrow, or open an existing guide.")
        hits = recent[ip]
        while hits and now - hits[0] > 3600:
            hits.popleft()
        if len(hits) >= PER_VISITOR:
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
async def generate(request: Request, name: str, docs_url: str = "", code: str = ""):
    name, docs_url = name.strip(), docs_url.strip()
    if not 2 <= len(name) <= 80:
        raise HTTPException(400, "Enter an app name or website (2 to 80 characters)")
    if ACCESS_CODE and code != ACCESS_CODE:
        raise HTTPException(403, "Wrong access code")
    if docs_url:
        check_docs_url(docs_url)

    slug = slugify(name)
    if load_guide(slug):   # already have one, no model call needed
        return StreamingResponse(iter([sse("done", {"slug": slug, "cached": True})]),
                                 media_type="text/event-stream")

    take_slot(request.client.host if request.client else "unknown")
    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def emit(stage, message):
        loop.call_soon_threadsafe(queue.put_nowait, ("progress", {"stage": stage, "message": message}))

    def work():
        try:
            result = generate_guide(name, docs_url or None, emit=emit)
            path = save_guide(result)
            loop.call_soon_threadsafe(queue.put_nowait, ("done", {"slug": path.stem, "cached": False}))
        except Exception as error:
            loop.call_soon_threadsafe(queue.put_nowait, ("failed", {"message": friendly(error)}))

    threading.Thread(target=work, daemon=True).start()

    async def stream():
        while True:
            event, data = await queue.get()
            yield sse(event, data)
            if event in ("done", "failed"):
                return

    return StreamingResponse(stream(), media_type="text/event-stream")


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def friendly(error: Exception) -> str:
    text = str(error)
    if "429" in text or "RESOURCE_EXHAUSTED" in text:
        return "The model is rate limited right now. Try again in a minute."
    if "Could not read any documentation" in text:
        return text
    return "Something went wrong while generating the guide. Try again, or add a docs URL."


@app.exception_handler(HTTPException)
async def http_error(request, error):
    return JSONResponse({"error": error.detail}, status_code=error.status_code)


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")


app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")
