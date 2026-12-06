import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUIDES_DIR = ROOT / "guides"
GENERATED_DIR = GUIDES_DIR / "generated"
SCHEMA_PATH = GUIDES_DIR / "guide.schema.json"


def load_env(path: Path = ROOT / ".env") -> None:
    """Read KEY=value lines from .env without overriding real environment variables."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


load_env()

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
# used when the main model is overloaded or out of quota
FALLBACK_MODEL = os.environ.get("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")
