RESEARCH_QUESTIONS = """\
0. The provider's official website, developer console URL and OAuth documentation URL.
1. Authorization and token endpoint URLs, and how scopes are requested.
2. Redirect URI rules: is HTTPS required, is http://localhost allowed, must the port match?
3. Scope classes: are some scopes sensitive, restricted, admin-only or high-privilege?
4. How other accounts or organizations install the app. Is any review needed to distribute it?
5. Marketplace, verification or security review programs: optional or required, requirements, review time.
6. Access token lifetime, refresh tokens, token rotation.
7. Are tokens issued per user, per workspace or per organization?
8. Who on the customer's side has to install or approve it (admin consent, super admin, workspace approval)?
9. Recent or upcoming changes (deprecations, new app platforms, dates) that make older tutorials wrong.
10. Prerequisites: account type, paid plan, verified domain, privacy policy, partner program.
"""

RESEARCH_SYSTEM = """\
You are researching how a developer sets up an OAuth app with one provider and gets it approved.

- The request contains pages from the provider's official documentation, each starting with "=== PAGE: <url>". Answer only from those pages.
- For each answer give a short verbatim quote and the URL of the page it came from.
- If the pages don't answer a question, write exactly "NOT FOUND". Do not guess or fill in from memory.
- Point out where two pages disagree, and where a page looks outdated or mentions a deprecation date.
- Today is {today}. Prefer current docs over legacy ones.

Answer under numbered headings that match the questions."""

FIND_DOCS_PROMPT = """\
List up to 8 URLs of the official developer documentation pages for setting up OAuth with {provider}.
Cover: how OAuth or authentication works, scopes and permissions, redirect URIs, app distribution or installation,
marketplace or app review requirements, token lifetimes and rate limits.
Use only pages on the provider's own domains, and only URLs you are confident exist.
Return a JSON array of strings."""

WRITER_SYSTEM = """\
You turn research notes into an OAuth setup guide, as JSON that follows the given schema.

Tiers: one tier per access path, easiest first. Make a separate tier for each of these that the notes mention:
- scopes or products that need no approval
- scopes or products with extra checks (verification, admin consent, a paid plan)
- a marketplace, listing or app review program
- a partner program, security assessment or contract
If the notes for question 5 name a marketplace or review program, a tier for it is required, even when the notes give no review time.

Difficulty depends on who has to approve:
- instant: nobody. Real users can connect within minutes.
- self_serve_checks: no provider review, but extra steps like publisher or domain verification, HTTPS, a paid plan or a customer admin's approval.
- review_required: the provider reviews the app before public use.
- gated: a third-party security assessment, a contract or a partnership.

Effort is the developer's own hands-on work. Wait is calendar time spent waiting on the provider. Give ranges. The "basis" field says where the number comes from. It starts with "estimate" when no page gives the number, and then it must not name a source. If the docs publish no review time, write "estimate, no published review time" and keep the range wide.

Step owners: "agent" when the step needs only text, code or reading; "you" when it needs identity, legal acceptance, money, account ownership or a recording, or when a person has to click Authorize, sign in or approve something; "provider" when it is only waiting. A test with real users is "you".

next_action is the one thing to start now, usually the step with the longest wait.
Blockers are written as symptom (exact error text if known), cause and fix. Gotchas are things that work today and break later.

Evidence rules:
- Every fact references evidence ids, and every evidence entry has a claim, a status and a source.
- Use status "sourced" only when the notes hold an official quote and URL for the claim. Put that URL in "source" and copy the quote exactly, word for word, into "quote". Never write a quote yourself. A sourced claim without an exact quote is downgraded.
- app.developer_console is the provider's own console URL, and only if it is in the notes. Leave it out otherwise.
- Gotchas and blockers are about setting up an OAuth app and handling its tokens. Leave out facts about the provider's other products (an MCP server, a different API).
- When the notes say NOT FOUND, write "Not stated in the docs" in the guide. Never write "NOT FOUND".
- Otherwise use "unverified" and say why in "note", for example "not stated in the official docs".
- Never use "tested" or "corrected". No test was run.
- Don't add facts that aren't in the notes, except estimates marked as estimates.

Set generated_by to "agent" and last_verified to {today}. Write short, plain sentences.

A hand-checked example of the expected style and level of detail:
{example}"""
