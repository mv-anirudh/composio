# Hands-on OAuth findings

Tested 2026-12-05 with `main.py` (Authorization Code + PKCE, Python standard library).
Status key: **Tested** = observed in a real attempt · **Sourced** = provider docs say so · **Unverified** = belief, not yet checked · **Wrong** = an earlier belief that testing disproved.

## GitHub (OAuth App)

| Finding | Status |
|---|---|
| Registration to first successful login: about 2 minutes, no review | Tested |
| Access token expires after 8 h (`expires_in` 28800) | Tested; Sourced |
| Refresh token issued, expires after about 182 days (`refresh_token_expires_in` 15724800) | Tested; Sourced ("six months without use") |
| Using a refresh token invalidates the old access and refresh tokens | Sourced |
| Newly registered apps on GitHub.com support only expiring user tokens from 2027-01-05 | Sourced |
| Redirect URLs containing a fragment are rejected from 2027-02-01 | Sourced |
| Loopback: a redirect URI with a different port from the registered callback still works. Docs show 127.0.0.1; test confirmed `localhost` too | Tested; partly Sourced |
| Non-loopback: host and port must match; path must be the callback or a subdirectory | Sourced |
| "GitHub issues no refresh token" | Wrong (earlier belief) |
| "A port mismatch fails on localhost" | Wrong (earlier belief) |

Source: https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps

## Google (External app, publishing status Testing, unverified)

| Finding | Status |
|---|---|
| Setup: project, branding, audience (External), test users, Web client with exact redirect URI | Tested |
| Access token expires after 1 h (`expires_in` 3599). Agents running longer must refresh mid-task | Tested |
| Refresh token needs `access_type=offline` (`prompt=consent` forces re-issue) | Tested with both set; without them Unverified |
| An `id_token` (OpenID Connect) is returned alongside the access token | Tested |
| Short scope names are echoed back in long form (`email` → `.../userinfo.email`) | Tested (broke our scope comparison) |
| Basic scopes only: no `refresh_token_expires_in` returned | Tested |
| Sensitive scope (`calendar.readonly`), account not a test user: `Error 403: access_denied`, "has not completed the Google verification process… can only be accessed by developer-approved testers" | Tested |
| Fix: add the account under Google Auth Platform → Audience → Test users | Tested |
| Sensitive and restricted (`gmail.readonly`) scopes work for test users while unverified | Tested |
| Testing mode + any sensitive or restricted scope: refresh token expires in 7 days (`604799`) | Tested; Google docs say the same (page still to cite) |
| `include_granted_scopes=true` merges earlier grants: the token held Calendar although only Gmail was requested | Tested |
| Basic scopes are not gated by the test-user list | Unverified (depends on which account the first login used) |
| Unverified-app warning wording and flow | Unverified (not yet recorded) |
| Going public with sensitive scopes needs Google verification; restricted scopes also need an annual CASA security assessment | Unverified here; to source |
| Testing mode is capped at 100 test users | Unverified; to source |

## Lessons for the product

- Two of my first predictions from memory were wrong in practice. Guides must label every claim as tested, sourced or unverified, and carry a "last verified" date, because providers change the rules.
- The integration code is nearly identical across providers. What differs, and what blocks developers, is token lifetime, refresh behaviour, test-user gates and review tiers.
- Developers hit Google's 7-day refresh expiry silently, a week after launch, if they stay in Testing mode with sensitive scopes.
