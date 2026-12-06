const app = document.getElementById("app");
const LABELS = {
  instant: "instant", self_serve_checks: "self-serve with checks",
  review_required: "review required", gated: "gated",
};

// build elements without innerHTML, so guide text can never inject markup
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(kid));
  }
  return el;
}

// replace the page contents, skipping empty slots and flattening nested lists
const mount = (...nodes) => app.replaceChildren(...nodes.flat(Infinity).filter(Boolean));

const badge = (cls, text) => h("span", { class: `badge ${cls}` }, text);
const range = (r) => (r.min === r.max ? `${r.min} ${r.unit}` : `${r.min} to ${r.max} ${r.unit}`);

const DAYS = { minutes: 1 / 1440, hours: 1 / 24, days: 1, weeks: 7, months: 30 };
const waitDays = (t) => (t.wait?.max || 0) * (DAYS[t.wait?.unit] || 0);
const stepsOf = (g) => g.tiers.flatMap((t) => ["develop", "launch"].flatMap((p) => t.phases?.[p] || []));
const countsText = (c) => `tested ${c.tested || 0} · sourced ${c.sourced || 0} · unverified ${c.unverified || 0}`;

// the answer to "what do I do first, and who does the work?", from the data the guide already has
function glance(g) {
  const steps = stepsOf(g);
  const count = (owner) => steps.filter((s) => s.owner === owner).length;
  const longest = [...g.tiers].sort((a, b) => waitDays(b) - waitDays(a))[0];
  const waits = waitDays(longest) > 0;
  const first = g.tiers[0];   // the easiest path is where most developers begin
  const youSteps = [...new Set(steps.filter((s) => s.owner === "you").map((s) => s.title))].slice(0, 4);
  return h("div", { class: "glance" },
    h("div", {}, h("b", {}, "Start with: "), first.next_action),
    // a slow tier is often optional, so say when it matters instead of telling everyone to start there
    waits && longest !== first ? h("div", {}, h("b", {}, `If you need ${longest.name}: `),
      `start it early. It waits ${range(longest.wait)} on the provider, so build while you wait.`) : null,
    h("div", {}, h("b", {}, "Who does the work: "),
      `the agent can do ${count("agent")} of ${steps.length} steps. You do ${count("you")}, the provider ${count("provider")}.`,
      youSteps.length ? ` You must: ${youSteps.join("; ")}.` : ""));
}

async function api(path) {
  const res = await fetch(path);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || "Request failed");
  return body;
}

/* ---------- library ---------- */
async function showLibrary() {
  document.title = "OAuth setup guides";
  mount(h("p", { class: "muted" }, "Loading..."));
  const guides = await api("/api/guides");

  const list = h("ul", { class: "list" }, guides.map((g) =>
    h("li", {}, h("a", { href: `#/guide/${g.slug}` },
      h("div", { class: "name" }, g.name),
      h("div", { class: "summary" }, g.summary),
      h("div", { class: "badges" },
        [...new Set(g.difficulties)].map((d) => badge(`d-${d}`, LABELS[d] || d)),
        // a guide is only "hand-tested" if some of its claims were really tested
        badge(g.curated ? ((g.counts?.tested || 0) > 0 ? "s-tested" : "s-sourced") : "s-unverified",
          g.curated ? ((g.counts?.tested || 0) > 0 ? "hand-tested" : "curated from docs") : "generated"),
        h("span", { class: "small muted" }, `${countsText(g.counts || {})} · verified ${g.last_verified}`))))));

  mount(
    h("h1", {}, "What it takes to connect an app to a provider"),
    h("p", { class: "muted" },
      "Register an OAuth app, get it approved, ship it. Each guide says how hard that is per access level, how long it takes, and what blocks people."),
    generateBox(),
    h("h2", {}, "Guides"),
    list);
}

function generateBox() {
  const name = h("input", { id: "name", required: true, maxlength: "80", placeholder: "Zoom, or linear.app" });
  const docs = h("input", { id: "docs", type: "url", placeholder: "Docs URL (optional)" });
  const code = h("input", { id: "code", placeholder: "only if the host set one" });
  const codeLabel = h("label", { hidden: true }, "Access code", code);
  const button = h("button", { type: "submit" }, "Generate guide");
  const log = h("ul", { class: "progress", "aria-live": "polite" });
  const error = h("p", { class: "error", role: "alert", hidden: true });

  const form = h("form", { class: "generate", onsubmit: async (event) => {
    event.preventDefault();
    button.disabled = true; error.hidden = true; log.replaceChildren();
    try {
      const slug = await runGeneration(name.value, docs.value, code.value, (stage, message) =>
        log.append(h("li", {}, h("span", { class: "stage" }, stage), message)));
      location.hash = `#/guide/${slug}`;
    } catch (e) {
      if (/access code/i.test(e.message)) codeLabel.hidden = false;
      error.textContent = e.message; error.hidden = false;
    } finally { button.disabled = false; }
  } },
    h("h2", {}, "Generate a guide for any app"),
    h("p", { class: "muted small" },
      "An agent reads the provider's public docs and writes the guide. It takes about a minute. Generated guides are labelled and never claim to be tested."),
    h("div", { class: "fields" },
      h("label", {}, "App name or website", name),
      h("label", {}, "Docs link", docs),
      codeLabel, button),
    log, error);
  return form;
}

// read the server's event stream with fetch so errors come back as readable text
async function runGeneration(name, docs, code, onProgress, refresh = false) {
  const query = new URLSearchParams({ name, docs_url: docs, code });
  if (refresh) query.set("refresh", "true");
  const res = await fetch(`/api/generate?${query}`);
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || "Request failed");

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let end;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, end); buffer = buffer.slice(end + 2);
      const event = /^event: (.*)$/m.exec(block)?.[1];
      const data = JSON.parse(/^data: (.*)$/m.exec(block)?.[1] || "{}");
      if (event === "progress") onProgress(data.stage, data.message);
      if (event === "failed") throw new Error(data.message);
      if (event === "done") return data.slug;
    }
  }
  throw new Error("The connection closed before the guide was ready.");
}

/* ---------- guide ---------- */
async function showGuide(slug) {
  mount(h("p", { class: "muted" }, "Loading..."));
  const g = await api(`/api/guides/${encodeURIComponent(slug)}`);
  document.title = `${g.app.name} OAuth setup guide`;
  const status = Object.fromEntries(g.evidence.map((e) => [e.id, e.status]));

  const refs = (ids) => (ids || []).map((id) =>
    h("a", { class: `ref s-${status[id] || "unverified"}`, href: `#ev-${id}`, title: `${status[id] || "unverified"}: ${id}` }, `[${id}]`));

  const tiers = g.tiers.map((t) => h("section", { class: "tier" },
    h("header", {}, h("h3", {}, t.name), badge(`d-${t.difficulty}`, LABELS[t.difficulty] || t.difficulty)),
    t.scopes?.length ? h("p", { class: "mono muted" }, t.scopes.join("  ")) : null,
    h("dl", { class: "numbers" },
      h("div", {}, h("dt", {}, "Your work"), h("dd", {}, range(t.effort), h("span", { class: "basis" }, t.effort.basis))),
      h("div", {}, h("dt", {}, "Waiting on the provider"), h("dd", {}, range(t.wait), h("span", { class: "basis" }, t.wait.basis)))),
    h("div", { class: "next" }, h("b", {}, "Start with: "), t.next_action),
    ["develop", "launch"].filter((p) => t.phases?.[p]?.length).map((p) => [
      h("div", { class: "phase" }, p === "develop" ? "Develop" : "Launch"),
      h("ol", { class: "steps" }, t.phases[p].map((s) => h("li", {},
        badge(`o-${s.owner}`, s.owner), " ",
        s.url ? h("a", { href: s.url, rel: "noopener" }, s.title) : s.title, refs(s.evidence),
        s.detail ? h("span", { class: "detail" }, s.detail) : null)))])));

  const tf = g.token_facts || {};
  const tokenRows = Object.entries(tf).filter(([k]) => k !== "evidence").map(([k, v]) =>
    h("tr", {}, h("th", {}, k.replaceAll("_", " ")), h("td", {}, String(v))));

  const gen = g.generation;
  const generated = g.generated_by === "agent";
  const counts = {};
  g.evidence.forEach((e) => { counts[e.status] = (counts[e.status] || 0) + 1; });

  // re-run the agent on this app when the provider's docs have changed
  const regenStatus = h("span", { class: "small muted" });
  const regen = generated ? h("button", { class: "copy", type: "button", onclick: async (e) => {
    const button = e.target; button.disabled = true; regenStatus.textContent = "Starting...";
    try {
      const code = new URLSearchParams(location.search).get("code") || "";
      const slug = await runGeneration(g.app.name, "", code, (stage, message) => { regenStatus.textContent = `${stage}: ${message}`; }, true);
      location.hash = `#/guide/${slug}`; route();
    } catch (err) {
      regenStatus.textContent = err.message;
    } finally { button.disabled = false; }
  } }, "Regenerate") : null;

  mount(
    h("a", { class: "back", href: "#/" }, "All guides"),
    h("h1", {}, g.app.name),
    h("div", { class: "meta" },
      h("span", {}, `Last verified ${g.last_verified}`),
      h("span", {}, generated ? "Written by the agent from public docs" : "Checked by hand"),
      g.app.developer_console ? h("a", { href: g.app.developer_console, rel: "noopener" }, "Developer console") : null,
      h("span", {}, countsText(counts)),
      h("button", { class: "copy", type: "button", onclick: (e) => {
        navigator.clipboard?.writeText(location.href); e.target.textContent = "Link copied";
      } }, "Copy link"),
      regen, regenStatus),
    h("p", { class: "verdict" }, g.summary),
    glance(g),
    generated ? h("div", { class: "note" },
      "This guide was generated by a model reading public documentation. Nobody ran these steps. ",
      `Evidence labelled "unverified" has no official source behind it.`,
      gen?.downgraded_claims?.length ? ` ${gen.downgraded_claims.length} claim(s) were downgraded because the agent could not find their quote on a page it read.` : "",
      gen?.dropped?.length ? ` ${gen.dropped.join(" ")}` : "") : null,

    h("h2", {}, "By access level"), tiers,

    g.prerequisites?.length ? [h("h2", {}, "Before you start"),
      h("ul", { class: "plain" }, g.prerequisites.map((p) => h("li", {}, p.item, p.required_for && p.required_for !== "all" ? ` (needed for ${p.required_for})` : "", refs(p.evidence))))] : null,

    g.blockers?.length ? [h("h2", {}, "What blocks you"),
      g.blockers.map((b) => h("div", { class: "blocker" },
        h("div", {}, h("b", {}, "Symptom: "), b.symptom),
        h("div", {}, h("b", {}, "Cause: "), b.cause),
        h("div", {}, h("b", {}, "Fix: "), b.fix, refs(b.evidence))))] : null,

    g.gotchas?.length ? [h("h2", {}, "Works today, breaks later"),
      h("ul", { class: "plain" }, g.gotchas.map((x) => h("li", {}, x.text, refs(x.evidence))))] : null,

    tokenRows.length ? [h("h2", {}, "Tokens"), h("table", {}, h("tbody", {}, tokenRows)), refs(tf.evidence)] : null,

    g.alternatives?.length ? [h("h2", {}, "Alternatives"), h("ul", { class: "plain" }, g.alternatives.map((a) => h("li", {}, a)))] : null,

    h("h2", {}, "Evidence"),
    h("table", {}, h("tbody", {}, g.evidence.map((e) => h("tr", { id: `ev-${e.id}` },
      h("td", { class: "mono" }, e.id),
      h("td", {}, badge(`s-${e.status}`, e.status)),
      h("td", {}, e.claim,
        e.quote ? h("div", { class: "small quote" }, `"${e.quote}"`) : null,
        e.note ? h("div", { class: "small muted" }, e.note) : null),
      h("td", { class: "small" }, linkify(e.source)))))),

    gen?.sources_read?.length ? [h("h2", {}, "Pages the agent read"),
      h("ul", { class: "plain small" }, gen.sources_read.map((s) => h("li", {}, h("a", { href: s.url, rel: "noopener" }, s.url))))] : null);
}

// show URLs in a source string as links, text otherwise
function linkify(text) {
  return (text || "").split(/(https?:\/\/[^\s;,)"']+)/).map((part) =>
    /^https?:\/\//.test(part) ? h("a", { href: part, rel: "noopener" }, part) : part);
}

/* ---------- routing ---------- */
async function route() {
  const match = /^#\/guide\/([\w-]+)$/.exec(location.hash);
  try {
    await (match ? showGuide(match[1]) : showLibrary());
    window.scrollTo(0, 0);
  } catch (e) {
    mount(h("p", { class: "error" }, e.message), h("a", { href: "#/" }, "Back to the guides"));
  }
}
addEventListener("hashchange", (e) => { if (!location.hash.startsWith("#ev-")) route(); });
route();
