import sys

from .agent import generate_guide
from .store import save_guide

usage = 'usage: python -m app "App name or website" [docs_url]'
if len(sys.argv) < 2:
    raise SystemExit(usage)

provider = sys.argv[1]
docs_url = sys.argv[2] if len(sys.argv) > 2 else None

guide = generate_guide(provider, docs_url)
print("saved:", save_guide(guide))
