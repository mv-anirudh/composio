"""
Minimal OAuth 2.0 Authorization Code + PKCE demo with two providers: GitHub and Google.
Standard library only: no pip install needed.

Run:
    1. Register an OAuth app with each provider you want to try (see README / chat notes):
         GitHub callback: http://localhost:3000/callback
         Google callback: http://localhost:3000/callback/google
    2. Put the credentials in a .env file next to this script (see .env.example)
    3. python demo/oauth_demo.py
    4. Open http://localhost:3000
"""

import base64
import hashlib
import html
import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def load_env(path: Path) -> None:
    """Tiny .env loader so secrets never live in the code."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


load_env(Path(__file__).resolve().parent.parent / ".env")

PORT = int(os.environ.get("PORT", 3000))
BASE = f"http://localhost:{PORT}"

# Google scope tiers. Google classifies scopes, and the class decides how much review you face.
GOOGLE_TIERS = {
    # Non-sensitive: basic sign-in. Light brand verification at most.
    "basic": "openid email profile",
    # Sensitive: Google verification (privacy policy, demo video, justification) before going public.
    "sensitive": "openid email profile https://www.googleapis.com/auth/calendar.readonly",
    # Restricted: verification plus an annual third-party security assessment (CASA).
    "restricted": "openid email profile https://www.googleapis.com/auth/gmail.readonly",
}

PROVIDERS = {
    "github": {
        "client_id": os.environ.get("GITHUB_CLIENT_ID") or os.environ.get("CLIENT_ID"),
        "client_secret": os.environ.get("GITHUB_CLIENT_SECRET") or os.environ.get("CLIENT_SECRET"),
        "authorize_url": "https://github.com/login/oauth/authorize",
        "token_url": "https://github.com/login/oauth/access_token",
        "user_url": "https://api.github.com/user",
        "redirect_uri": f"{BASE}/callback",  # kept as-is so the existing GitHub app still works
        "scope": lambda tier: "read:user",
        "extra_params": {},
        "user_label": lambda u: u.get("login"),
    },
    "google": {
        "client_id": os.environ.get("GOOGLE_CLIENT_ID"),
        "client_secret": os.environ.get("GOOGLE_CLIENT_SECRET"),
        "authorize_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "user_url": "https://openidconnect.googleapis.com/v1/userinfo",
        "redirect_uri": f"{BASE}/callback/google",
        "scope": lambda tier: GOOGLE_TIERS.get(tier, GOOGLE_TIERS["basic"]),
        # Google only returns a refresh token if you ask for offline access,
        # and prompt=consent forces it again on repeat logins.
        "extra_params": {"access_type": "offline", "prompt": "consent", "include_granted_scopes": "true"},
        "user_label": lambda u: u.get("email"),
    },
}

# state -> (provider, code_verifier, requested_scope). A real app would use a server-side session.
pending: dict[str, tuple[str, str, str]] = {}


def make_pkce() -> tuple[str, str]:
    """Return (code_verifier, code_challenge) per RFC 7636, method S256."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


def http_json(url: str, data: dict | None = None, token: str | None = None) -> dict:
    headers = {"Accept": "application/json", "User-Agent": "oauth-learning-demo"}
    body = None
    if data is not None:
        body = urllib.parse.urlencode(data).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:  # providers put useful error details in the body
        return {"http_status": e.code, **json.loads(e.read() or b"{}")}


def esc(value) -> str:
    return html.escape(str(value))


class Handler(BaseHTTPRequestHandler):
    def send_html(self, body: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        page = f"<!doctype html><body style='font-family:sans-serif;max-width:44rem;margin:3rem auto;line-height:1.5'>{body}</body>"
        self.wfile.write(page.encode())

    def do_GET(self) -> None:
        url = urllib.parse.urlparse(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        parts = url.path.strip("/").split("/")

        if url.path == "/":
            links = []
            for name, p in PROVIDERS.items():
                if not p["client_id"]:
                    links.append(f"<li>{name}: <em>not configured (missing client id in .env)</em></li>")
                elif name == "google":
                    tiers = " · ".join(f"<a href='/login/google?tier={t}'>{t}</a>" for t in GOOGLE_TIERS)
                    links.append(f"<li>Connect Google: {tiers}</li>")
                else:
                    links.append(f"<li><a href='/login/{name}'>Connect {name.title()}</a></li>")
            self.send_html(f"<h1>OAuth demo</h1><ul>{''.join(links)}</ul>")

        # Step 1: send the user to the provider's consent screen.
        elif parts[0] == "login" and len(parts) == 2 and parts[1] in PROVIDERS:
            name = parts[1]
            p = PROVIDERS[name]
            scope = p["scope"](query.get("tier", "basic"))
            state = secrets.token_urlsafe(16)  # CSRF protection
            verifier, challenge = make_pkce()  # stops stolen codes being reused
            pending[state] = (name, verifier, scope)
            params = {
                "client_id": p["client_id"],
                "redirect_uri": p["redirect_uri"],  # must match the app's registration
                "response_type": "code",
                "scope": scope,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                **p["extra_params"],
            }
            print(f"[1] {name}: redirecting to consent screen, scope={scope!r}")
            self.send_response(302)
            self.send_header("Location", f"{p['authorize_url']}?{urllib.parse.urlencode(params)}")
            self.end_headers()

        # Step 2: the provider sends the user back with a one-time code.
        # GitHub uses /callback (its original registration); Google uses /callback/google.
        elif parts[0] == "callback":
            if "error" in query:
                return self.send_html(f"<h1>Provider returned an error</h1><pre>{esc(query)}</pre>", 400)
            entry = pending.pop(query.get("state", ""), None)
            if not entry:
                return self.send_html("<h1>Invalid state</h1><p>Possible CSRF, or the server restarted.</p>", 400)
            name, verifier, requested = entry
            p = PROVIDERS[name]
            print(f"[2] {name}: got code, exchanging it for tokens")

            # Step 3: swap the code for tokens (server-to-server, secret included).
            tokens = http_json(p["token_url"], {
                "client_id": p["client_id"],
                "client_secret": p["client_secret"],
                "code": query["code"],
                "redirect_uri": p["redirect_uri"],
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            })
            if "access_token" not in tokens:
                safe = {k: v for k, v in tokens.items() if "token" not in k}
                return self.send_html(f"<h1>Token exchange failed</h1><pre>{esc(safe)}</pre>", 400)
            granted = tokens.get("scope", "")
            print(f"[3] {name}: tokens received, granted scope={granted!r}")

            # Step 4: call an API as the user.
            user = http_json(p["user_url"], token=tokens["access_token"])
            print(f"[4] {name}: API call succeeded for {p['user_label'](user)}")

            # Google echoes short scope names back in long form, so normalize before comparing.
            aliases = {
                "email": "https://www.googleapis.com/auth/userinfo.email",
                "profile": "https://www.googleapis.com/auth/userinfo.profile",
            }
            norm = lambda s: {aliases.get(x, x) for x in s.replace(",", " ").split()}
            missing = norm(requested) - norm(granted)
            self.send_html(
                f"<h1>{esc(name.title())}: connected as {esc(p['user_label'](user))}</h1>"
                f"<p>Requested scopes: <code>{esc(requested)}</code><br>"
                f"Granted scopes: <code>{esc(granted)}</code><br>"
                f"Requested but not granted: <code>{esc(' '.join(sorted(missing)) or 'none')}</code><br>"
                f"Token type: <code>{esc(tokens.get('token_type'))}</code><br>"
                f"Refresh token issued: <code>{'refresh_token' in tokens}</code><br>"
                f"Access token expires in (s): <code>{esc(tokens.get('expires_in', 'never (not sent)'))}</code><br>"
                f"Refresh token expires in (s): <code>{esc(tokens.get('refresh_token_expires_in', 'not sent'))}</code><br>"
                f"Response fields: <code>{esc(', '.join(sorted(tokens)))}</code></p>"
                "<p>Tokens are deliberately not shown. Treat them like passwords.</p>"
                "<p><a href='/'>Back</a></p>"
            )
        else:
            self.send_html("Not found", 404)

    def log_message(self, *args) -> None:  # keep the console readable
        pass


if __name__ == "__main__":
    configured = [n for n, p in PROVIDERS.items() if p["client_id"] and p["client_secret"]]
    if not configured:
        raise SystemExit("No provider configured. Add credentials to .env (see .env.example).")
    print(f"Configured: {', '.join(configured)}")
    print(f"Open {BASE}")
    HTTPServer(("localhost", PORT), Handler).serve_forever()
