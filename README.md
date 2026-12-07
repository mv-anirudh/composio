# OAuth setup guides

Before an agent can connect to a user's Slack or Gmail, the developer has to register an OAuth app with that provider, and sometimes get it approved. That takes two minutes for GitHub and weeks of review for Gmail. This project writes a guide for each provider that says how hard it is, how long it takes, what blocks you, and which steps an agent can do for you.

Every claim in a guide is labelled **tested**, **sourced** (with a link) or **unverified**.

**Live:** https://composio-3sxv.onrender.com (the free host sleeps when idle, so the first load can take about a minute).

## Run it

Python 3.12.

```
python -m venv .venv
.venv\Scripts\activate         # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env         # macOS/Linux: cp .env.example .env. Then add your GEMINI_API_KEY
python -m app "Zoom"          # writes guides/generated/zoom.json
python -m app "Zoom" https://developers.zoom.us/docs/   # optional: give it a docs page to start from
```

Web app: `uvicorn app.server:app --port 8000`, then open http://localhost:8000. It lists the guides, shows each one, and has a box that generates a guide for any app with live progress.

Tests: `pip install pytest`, then `pytest`.

## What's in the repo

- `guides/` holds the guide format (`guide.schema.json`) and five library guides. GitHub and Google I tested by hand. Slack, Microsoft and HubSpot are written from the official docs and say so. I drafted them with Claude and checked them against the sources.
- `app/` is the generator for any other app, and `app/server.py` is the web server. The pages are plain HTML, CSS and JavaScript in `web/`.
- `demo/oauth_demo.py` is a small OAuth client for GitHub and Google. I used it to test real provider behaviour.
- `docs/findings.md` lists what those tests showed, including two things I had wrong.
- `app/verify.py` re-checks every guide against its sources and writes `docs/verification.md`.

## How a guide is generated

This is a fixed workflow (read, write, check, audit), not a free-running agent. The model never chooses its own tools, which keeps it cheap and predictable on a free key.

1. **Research.** The model suggests the provider's doc pages. Its memory is often out of date, so the agent also starts from each site's home page, then follows the most relevant links two hops deep (OAuth, scopes, review, tokens). It reads up to 10 pages. Gemini answers the same eleven questions from those pages only, with a quote and URL for each answer.
2. **Write.** A second call turns the notes into JSON that follows the schema. The prompt asks for one tier per access path (open, extra checks, marketplace or review, partner), and for an exact quote with every sourced claim.
3. **Check.** The JSON is validated. If it fails, the model gets the errors and one more try. If it still fails, nothing is saved.
4. **Audit.** A "sourced" claim stays sourced only if its exact quote is found, word for word, on a page the agent read. The link is then set to the page that holds the quote. Otherwise the claim becomes "unverified". A generated guide can never say "tested". A developer-console link that is not on the provider's own site is dropped.

## Keeping guides current

Provider rules change. `python -m app.verify` fetches the cited pages again and reports each claim as confirmed, link ok, changed or broken. A generated guide has a **Regenerate** button that re-runs the agent. In production I would run the check weekly and send changed guides to a person for review before they replace the old one.

## Deploying

The live site runs on Render's free tier.

- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn app.server:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"`
- Environment variables: `GEMINI_API_KEY` (required). Optional: `ACCESS_CODE`, `PER_VISITOR_PER_HOUR`, `DAILY_LIMIT`.
- The free disk is wiped on every deploy, so generated guides do not last. The five library guides are in the repo and always load.

## Limits on the live generator

The model runs on a free API key, so the server protects it: a guide that already exists is returned without a model call, limits on new guides per visitor and per day are available but off by default (`PER_VISITOR_PER_HOUR`, `DAILY_LIMIT`; 0 means no limit). Visitors are told apart by the `X-Forwarded-For` header, because behind a host's proxy every request looks like it comes from the proxy. Two people asking for the same app at once start one run. Set `ACCESS_CODE` to require a code. Docs URLs that point at a private network are refused.

## Decisions

- Difficulty is set per access level, not per app. Google sign-in is instant, Calendar needs review, and Gmail needs a yearly security assessment.
- Four named tiers (instant, self-serve with checks, review required, gated) say who has to approve, which a score can't.
- Effort and waiting are separate numbers, because a few days of work plus weeks of waiting is a different plan.
- Every step has an owner: agent, you, or provider.

## Limits

- I tested only GitHub and Google by hand. The other three guides come from official docs and say so.
- Effort hours for the slow tiers are my estimates, and the guides label them that way.
- Generated guides use Gemini 3.5 Flash-Lite on the free tier, which has no web search. The agent crawls docs itself instead, so it can miss pages that need JavaScript to render. You can give it a starting docs URL.
- It is a small model, so expect more "unverified" claims than in the hand-checked guides.
- A generated guide is one pass over up to 10 pages. It can miss an access path. In an early Notion run it missed the Marketplace review, and a LinkedIn run linked to the wrong company's console. I changed the tier prompt, the example and the console check after those runs.
- The quote check shows a guide matches its sources. It does not show the docs are right or the steps work. Only a real setup attempt does that.
- Review times are rarely published, so wait figures are estimates and say so.
- Provider rules change. Each guide shows when it was last verified.
