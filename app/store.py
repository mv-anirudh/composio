import json
import re
from collections import Counter
from pathlib import Path

from .config import GENERATED_DIR, GUIDES_DIR


def slugify(text: str) -> str:
    text = re.sub(r"https?://", "", text.lower())
    text = re.sub(r"^www\.", "", text)
    text = re.sub(r"\.(com|io|dev|org|net|ai|co)(/.*)?$", "", text)
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:48] or "app"


def _find(slug: str) -> Path | None:
    for folder in (GUIDES_DIR, GENERATED_DIR):
        path = folder / f"{slug}.json"
        if path.exists():
            return path
    return None


def load_guide(slug: str) -> dict | None:
    path = _find(slugify(slug))
    return json.loads(path.read_text(encoding="utf-8")) if path else None


def save_guide(guide: dict) -> Path:
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    slug = slugify(guide["app"].get("slug") or guide["app"]["name"])
    path = GENERATED_DIR / f"{slug}.json"
    path.write_text(json.dumps(guide, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def list_guides() -> list[dict]:
    """One summary per guide. Curated guides come first, then generated ones."""
    summaries = []
    for folder, curated in ((GUIDES_DIR, True), (GENERATED_DIR, False)):
        if not folder.exists():
            continue
        for path in sorted(folder.glob("*.json")):
            if path.name == "guide.schema.json":
                continue
            guide = json.loads(path.read_text(encoding="utf-8"))
            summaries.append({
                "slug": path.stem,
                "name": guide["app"]["name"],
                "summary": guide["summary"],
                "difficulties": [t["difficulty"] for t in guide["tiers"]],
                "last_verified": guide["last_verified"],
                "curated": curated,
                "counts": dict(Counter(e["status"] for e in guide["evidence"])),
            })
    return summaries
