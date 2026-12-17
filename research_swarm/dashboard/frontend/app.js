// Research Swarm dashboard. Plain JS, no build step. All text from sources is
// untrusted: it is always escaped before it reaches the DOM.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtTime = (iso) => (iso ? new Date(iso).toLocaleString() : "—");
const short = (iso) => (iso ? new Date(iso).toLocaleTimeString() : "");
const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? u : null);

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch (_) { /* not json */ }
    throw new Error(`${r.status}: ${typeof msg === "string" ? msg : JSON.stringify(msg)}`);
  }
  return r.json();
}

// ------------------------------------------------------------- theme
const root = document.documentElement;
if (localStorage.getItem("rs-theme") === "dark" || (!localStorage.getItem("rs-theme") && matchMedia("(prefers-color-scheme: dark)").matches)) root.classList.add("dark");
$("#theme").onclick = () => { root.classList.toggle("dark"); localStorage.setItem("rs-theme", root.classList.contains("dark") ? "dark" : "light"); };

// ------------------------------------------------------------- router
let cleanup = [];
function onLeave(fn) { cleanup.push(fn); }
async function route() {
  cleanup.forEach((f) => f()); cleanup = [];
  const h = location.hash.replace(/^#\/?/, "");
  const [page, id] = h.split("/");
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("active", a.dataset.nav === (page || "home")));
  const view = $("#view");
  try {
    if (!page) await homeView(view);
    else if (page === "new") await newRunView(view);
    else if (page === "agents") await agentsView(view);
    else if (page === "system") await systemView(view);
    else if (page === "run" && id) await runView(view, decodeURIComponent(id));
    else view.innerHTML = "<p>Not found.</p>";
  } catch (e) { view.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
addEventListener("hashchange", route);

// ------------------------------------------------------------- home
async function homeView(view) {
  const [stats, runs] = await Promise.all([api("/api/stats"), api("/api/runs")]);
  const s = (k, v) => `<div class="card stat"><div class="v">${esc(v ?? "—")}</div><div class="k">${esc(k)}</div></div>`;
  view.innerHTML = `
    <h1>Overview</h1>
    <div class="grid g4">
      ${s("Investigations", stats.projects)}${s("Active", stats.active)}${s("Agents in roster", stats.total_agents)}
      ${s("Sources", stats.sources)}${s("Documents read", stats.documents)}${s("Claims", stats.claims)}${s("Verified / strong", stats.claims_verified)}
      ${s("Contradictions", stats.contradictions)}${s("Agents working now", stats.active_agents)}${s("Avg quality", stats.avg_quality)}
    </div>
    <div class="card" style="margin-top:14px">
      <div class="row" style="justify-content:space-between"><h2>Investigations</h2><a href="#/new"><button class="primary">New investigation</button></a></div>
      ${runs.length ? `<div class="scroll"><table><tr><th>Topic</th><th>Mode</th><th>Status</th><th>Wave</th><th class="num">Sources</th><th class="num">Claims</th><th class="num">Quality</th><th>Updated</th></tr>
      ${runs.map((r) => `<tr><td><a href="#/run/${encodeURIComponent(r.id)}">${esc(r.topic.slice(0, 110))}</a><div class="muted small">${esc(r.id)}</div></td>
        <td>${esc(r.mode)}</td><td class="s-${esc(r.status)}">${esc(r.status)}</td><td>${esc(r.current_wave || "")}</td>
        <td class="num">${r.counts.sources}</td><td class="num">${r.counts.claims}</td><td class="num">${esc(r.quality ?? "—")}</td><td class="small">${fmtTime(r.updated_at)}</td></tr>`).join("")}
      </table></div>` : `<p class="muted">No investigations yet. Start one here or with <code>research-swarm research --topic "…"</code>.</p>`}
    </div>`;
  const t = setInterval(() => { if (location.hash.replace(/^#\/?/, "") === "") homeView(view).catch(() => {}); }, 8000);
  onLeave(() => clearInterval(t));
}

// ------------------------------------------------------------- new run
async function newRunView(view) {
  const [roster, health] = await Promise.all([api("/api/agents"), api("/api/health")]);
  const modes = Object.entries(roster.modes);
  const models = (health.model.models || []).map((m) => m.name);
  view.innerHTML = `
    <h1>New investigation</h1>
    <div class="grid g2">
      <form class="card" id="f">
        <label>Research topic</label><textarea name="topic" required minlength="3" maxlength="2000" placeholder="What should the swarm investigate?"></textarea>
        <label>Research mode</label><select name="mode">${modes.map(([k, v]) => `<option value="${esc(k)}" ${k === "deep" ? "selected" : ""}>${esc(k)} — ${esc(v.description || "")}</option>`).join("")}</select>
        <label>Extra research angles (comma-separated, optional)</label><input type="text" name="angles" placeholder="e.g. pricing, regulation in India">
        <div class="grid g2">
          <div><label>Max waves</label><input type="number" name="max_waves" min="3" max="30" placeholder="mode default"></div>
          <div><label>Max queries</label><input type="number" name="max_queries" min="5" max="2000" placeholder="mode default"></div>
          <div><label>Max documents</label><input type="number" name="max_documents" min="0" max="500" placeholder="mode default"></div>
          <div><label>Time budget (minutes)</label><input type="number" name="max_minutes" min="1" max="1440" placeholder="mode default"></div>
          <div><label>Follow-up rounds</label><input type="number" name="follow_up_rounds" min="0" max="5" placeholder="mode default"></div>
          <div><label>Resource profile</label><select name="profile"><option value="">auto (${esc(health.resources.profile)})</option><option>lightweight</option><option>balanced</option><option>high_capacity</option></select></div>
        </div>
        <label><input type="checkbox" name="local_llm" ${health.model.available ? "" : "disabled"}> Use local model via Ollama ${health.model.available ? "" : "(Ollama not reachable: deterministic mode only)"}</label>
        <label>Model</label><select name="model" ${models.length ? "" : "disabled"}><option value="">automatic choice</option>${models.map((m) => `<option>${esc(m)}</option>`).join("")}</select>
        <details style="margin-top:10px"><summary class="small">Disable specific agents</summary>
          <div class="small" style="columns:2">${roster.agents.map((a) => `<div><label style="margin:2px 0;color:var(--text)"><input type="checkbox" name="disable" value="${esc(a.id)}"> ${esc(a.number)}. ${esc(a.name)}</label></div>`).join("")}</div>
        </details>
        <div class="row" style="margin-top:14px"><button class="primary" type="submit">Start investigation</button><span id="msg" class="small"></span></div>
      </form>
      <div class="card"><h2>Before you start</h2>
        <p class="small">Search providers configured on this machine:</p>
        <table class="small">${Object.entries(health.providers).map(([k, p]) => `<tr><td>${esc(k)}</td><td class="${p.configured ? "s-ok" : "muted"}">${p.configured ? "configured" : esc(p.reason)}</td><td class="s-${esc(p.last_status || "")}">${esc(p.last_status || "")}</td></tr>`).join("")}</table>
        <p class="small muted">Providers that are unconfigured, blocked or rate-limited are reported as such in the run and its reports; nothing is claimed for an engine that was not searched.</p>
      </div>
    </div>`;
  $("#f").onsubmit = async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    const num = (k) => (fd.get(k) ? Number(fd.get(k)) : null);
    const body = {
      topic: fd.get("topic"), mode: fd.get("mode"),
      angles: String(fd.get("angles") || "").split(",").map((s) => s.trim()).filter(Boolean),
      disable: fd.getAll("disable"), local_llm: !!fd.get("local_llm"), model: fd.get("model") || null,
      max_waves: num("max_waves"), max_queries: num("max_queries"), max_documents: num("max_documents"),
      max_minutes: num("max_minutes"), follow_up_rounds: num("follow_up_rounds"), profile: fd.get("profile") || null,
    };
    $("#msg").textContent = "Starting…";
    try { const r = await api("/api/runs", { method: "POST", body: JSON.stringify(body) }); location.hash = `#/run/${encodeURIComponent(r.run_id)}`; }
    catch (e) { $("#msg").innerHTML = `<span class="err">${esc(e.message)}</span>`; }
  };
}

// ------------------------------------------------------------- roster
async function agentsView(view) {
  const r = await api("/api/agents");
  view.innerHTML = `<h1>Agent roster (${r.agents.length})</h1>
    ${Object.entries(r.departments).map(([d, name]) => `<div class="card" style="margin-bottom:12px"><h2>${esc(d)}. ${esc(name)}</h2>
      <table><tr><th>#</th><th>Agent</th><th>Waves</th><th>Tools</th><th>Instruction</th></tr>
      ${r.agents.filter((a) => a.department === d).map((a) => `<tr><td>${esc(a.number)}</td><td><b>${esc(a.name)}</b><div class="muted small">${esc(a.id)}</div></td>
        <td>${(a.waves || []).map((w) => `<span class="chip">${esc(w)}</span>`).join("")}</td><td>${(a.tools || []).map((w) => `<span class="chip">${esc(w)}</span>`).join("")}</td>
        <td class="small">${esc(a.instruction)}</td></tr>`).join("")}</table></div>`).join("")}`;
}

// ------------------------------------------------------------- system
async function systemView(view) {
  const h = await api("/api/health");
  $("#version").textContent = "v" + h.version;
  const m = h.model;
  view.innerHTML = `<h1>System</h1><div class="grid g2">
    <div class="card"><h2>Local model gateway (Ollama)</h2>
      <p>Status: <b class="${m.available ? "s-ok" : "s-failed"}">${m.available ? "available" : "unavailable"}</b> ${m.version ? "· v" + esc(m.version) : ""} ${m.error ? `<span class="small muted">${esc(m.error)}</span>` : ""}</p>
      <p class="small">Selected default: <b>${esc(m.selected || "none")}</b> · binary: ${esc(m.ollama_binary || "not found")}</p>
      <table class="small"><tr><th>Model</th><th>Family</th><th>Params</th><th>Quant</th><th class="num">GB</th><th>Licence</th></tr>
      ${(m.models || []).map((x) => `<tr><td>${esc(x.name)}</td><td>${esc(x.family)}</td><td>${esc(x.parameter_size)}</td><td>${esc(x.quantization)}</td><td class="num">${esc(x.size_bytes ? (x.size_bytes / 1e9).toFixed(1) : "")}</td><td>${esc(x.licence || "")}</td></tr>`).join("")}</table>
      ${m.available ? "" : `<p class="small">Without a local model every function runs on deterministic algorithms; reports say which method produced each output.</p>`}
    </div>
    <div class="card"><h2>Resources</h2>
      <p class="small">Profile <b>${esc(h.resources.profile)}</b> · ${esc(h.resources.hardware.cpu_count)} CPUs · ${esc(h.resources.hardware.ram_gb)} GB RAM · ${esc(h.resources.hardware.cpu || h.resources.hardware.machine)} · GPU ${esc(h.resources.hardware.gpu)}</p>
      <p class="small">Concurrent agents ${esc(h.resources.max_concurrent_agents)} · fetches ${esc(h.resources.max_concurrent_fetches)} · local model calls ${esc(h.resources.max_local_model_calls)}</p>
      <p class="small">CPU ${esc(h.resources.sample.cpu_percent)}% · RAM ${esc(h.resources.sample.ram_percent)}% · dashboard RSS ${esc(h.resources.sample.process_rss_mb)} MB · DB ${esc(h.db_mb)} MB · cache entries ${esc(h.cache.entries)}</p>
    </div></div>
    <div class="card" style="margin-top:14px"><h2>Search providers</h2><table><tr><th>Provider</th><th>Kind</th><th>Access</th><th>Configured</th><th>Last status</th><th class="num">OK</th><th class="num">Errors</th><th>Last error</th></tr>
    ${Object.entries(h.providers).map(([k, p]) => `<tr><td>${esc(k)}</td><td>${esc(p.kind)}</td><td>${esc(p.access)}</td><td class="${p.configured ? "s-ok" : "muted"}">${p.configured ? "yes" : esc(p.reason)}</td>
      <td class="s-${esc(p.last_status || "")}">${esc(p.last_status || "never used")}</td><td class="num">${esc(p.ok_count ?? "")}</td><td class="num">${esc(p.error_count ?? "")}</td><td class="small">${esc(p.last_error || "")}</td></tr>`).join("")}</table></div>`;
}

// ------------------------------------------------------------- run view
const TABS = ["overview", "agents", "activity", "sources", "claims", "contradictions", "graph", "searches", "reports"];
async function runView(view, runId) {
  let tab = sessionStorage.getItem("rs-tab") || "overview";
  if (!TABS.includes(tab)) tab = "overview";
  view.innerHTML = `<div id="runhead"></div><div class="tabs">${TABS.map((t) => `<button data-tab="${t}">${t}</button>`).join("")}</div><div id="tabbody"></div>`;
  const events = [];
  let ws = null;
  const renderHead = async () => {
    const d = await api(`/api/runs/${encodeURIComponent(runId)}`);
    const r = d.run, c = d.counts, live = r.status === "running";
    $("#runhead").innerHTML = `
      <div class="row" style="justify-content:space-between"><div><h1>${esc(r.topic)}</h1>
        <div class="small muted"><span class="pill-live ${live ? "on" : ""}"></span><span class="s-${esc(r.status)}">${esc(r.status)}</span>
         · mode ${esc(r.mode)} · wave ${esc(r.current_wave || "—")} · created ${fmtTime(r.created_at)} ${r.control && r.control !== "run" ? `· control: ${esc(r.control)}` : ""}
         ${d.plan.local_model ? `· local model ${esc(d.plan.local_model)}` : "· deterministic mode"} ${d.plan.stop_reason ? `· stopped: ${esc(d.plan.stop_reason)}` : ""}</div></div>
        <div class="row">
          <button data-act="pause" ${live ? "" : "disabled"}>Pause</button>
          <button data-act="resume" ${live || r.status === "completed" ? "disabled" : ""}>Resume</button>
          <button data-act="stop" ${live ? "" : "disabled"}>Stop</button>
          <button data-act="retry" ${live ? "disabled" : ""} title="Reset failed tasks and resume">Retry failed</button>
        </div></div>
      <div class="grid g4" style="margin-top:10px">
        ${[["sources", c.sources], ["documents", c.documents], ["claims", c.claims], ["verified/strong", c.claims_verified], ["gaps", c.gaps], ["contradictions", c.contradictions], ["entities", c.entities], ["searches", c.searches], ["tasks done", `${d.tasks.done || 0}/${Object.values(d.tasks).reduce((a, b) => a + b, 0)}`], ["quality", d.quality ? d.quality.overall : "—"]]
          .map(([k, v]) => `<div class="card stat"><div class="v">${esc(v)}</div><div class="k">${esc(k)}</div></div>`).join("")}
      </div>`;
    $("#runhead").querySelectorAll("[data-act]").forEach((b) => (b.onclick = async () => {
      b.disabled = true;
      try { await api(`/api/runs/${encodeURIComponent(runId)}/${b.dataset.act}`, { method: "POST" }); } catch (e) { alert(e.message); }
      setTimeout(renderHead, 600);
    }));
    return d;
  };
  let detail = await renderHead();

  const body = $("#tabbody");
  const show = async (t) => {
    tab = t; sessionStorage.setItem("rs-tab", t);
    view.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === t));
    body.innerHTML = `<p class="muted">Loading…</p>`;
    try { await RENDER[t](body, runId, detail, events); } catch (e) { body.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  };
  view.querySelectorAll(".tabs button").forEach((b) => (b.onclick = () => show(b.dataset.tab)));

  // live updates: relayed from the events table only
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/runs/${encodeURIComponent(runId)}`);
  let lastStatus = detail.run.status, refreshTimer = null;
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.events?.length) { events.push(...msg.events); if (events.length > 2000) events.splice(0, events.length - 2000); }
    if (tab === "activity") appendFeed(msg.events || []);
    if (msg.type === "update" && (msg.events?.length || msg.status !== lastStatus)) {
      lastStatus = msg.status;
      clearTimeout(refreshTimer);
      refreshTimer = setTimeout(async () => { detail = await renderHead(); if (tab === "overview" || tab === "agents") show(tab); }, 1500);
    }
  };
  onLeave(() => { ws && ws.close(); clearTimeout(refreshTimer); });
  await show(tab);
}

function feedLine(e) {
  return `<div><span class="t">${esc(short(e.ts))}</span><span class="ty">${esc(e.type)}</span>${e.agent_id ? `<b>${esc(e.agent_id)}</b> ` : ""}${esc(e.message)}</div>`;
}
function appendFeed(evs) {
  const f = $("#feed");
  if (!f || !evs.length) return;
  const atBottom = f.scrollTop + f.clientHeight >= f.scrollHeight - 30;
  f.insertAdjacentHTML("beforeend", evs.map(feedLine).join(""));
  if (atBottom) f.scrollTop = f.scrollHeight;
}

const RENDER = {
  async overview(body, runId, d) {
    const p = d.plan, q = d.quality;
    const rounds = (obj) => Object.entries(obj || {}).flatMap(([r, v]) => (Array.isArray(v) ? v : [v]).map((x) => ({ round: r, ...x })));
    body.innerHTML = `<div class="grid g2">
      <div class="card"><h2>Research angles</h2>${(p.angles || []).map((a) => `<div style="margin-bottom:6px"><b>${esc(a.name)}</b>
        <div class="small muted">${esc(a.question || "")}</div></div>`).join("") || `<p class="muted">Not planned yet.</p>`}
        <p class="small muted">Planning method: ${esc(p.planning_method || "—")}</p>
        ${(p.hypotheses || []).length ? `<h3>Hypotheses under test</h3>${p.hypotheses.map((h) => `<div class="small">• ${esc(h.statement || h.text || h)}</div>`).join("")}` : ""}
        ${d.run.status !== "completed" ? `<div class="row" style="margin-top:10px"><input type="text" id="angle" placeholder="Add a research angle" style="flex:1;width:auto"><button id="addangle">Add</button></div>` : ""}</div>
      <div class="card"><h2>Waves</h2><div>${(p.waves_executed || []).map((w) => `<span class="chip s-done">✓ ${esc(w)}</span>`).join("") || `<p class="muted small">No wave finished yet.</p>`}
        ${d.run.status === "running" && d.run.current_wave ? `<span class="chip s-running">▶ ${esc(d.run.current_wave)}</span>` : ""}</div>
        <h3>Tasks</h3>${Object.entries(d.tasks).map(([k, v]) => `<span class="chip s-${esc(k)}">${esc(k)}: ${esc(v)}</span>`).join("")}
        <h3>Orchestrator decisions</h3>${rounds(p.decisions).map((x) => `<div class="small">• after round ${esc(x.round)}: ${x.go ? "continue" : "stop"} — ${esc(x.reason || "")}</div>`).join("") || `<p class="muted small">None yet.</p>`}
        ${p.stop_reason ? `<p class="small"><b>Stop reason:</b> ${esc(p.stop_reason)}</p>` : ""}
        ${d.checkpoint.saved_at ? `<p class="small muted">Last checkpoint #${esc(d.checkpoint.checkpoint_seq)} at ${fmtTime(d.checkpoint.saved_at)} · ${esc(d.checkpoint.last_successful_operation || "")} · resumed ${esc(d.checkpoint.resumed_count || 0)}×</p>` : ""}</div>
      <div class="card"><h2>Quality score</h2>${q ? `<div class="stat"><div class="v">${esc(q.overall)} / 100</div><div class="k">${esc(q.tier || "")}</div></div>
        <table class="small">${Object.entries(q.components || {}).map(([k, v]) => `<tr><td>${esc(k.replace(/_/g, " "))}</td><td class="num">${esc(typeof v === "object" ? v.score : v)}</td><td class="muted">${esc(typeof v === "object" ? v.explanation || "" : "")}</td></tr>`).join("")}</table>
        ${(q.notes || []).map((n) => `<p class="small muted">${esc(n)}</p>`).join("")}` : `<p class="muted">Computed during gap analysis and quality control.</p>`}</div>
      <div class="card"><h2>Coverage &amp; availability</h2>
        ${p.coverage ? `<table class="small"><tr><th>Angle</th><th class="num">Sources</th><th class="num">With claims</th><th class="num">Claims</th><th>Covered</th></tr>${Object.entries(p.coverage).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${esc(v.sources_found ?? "")}</td><td class="num">${esc(v.sources_with_claims ?? "")}</td><td class="num">${esc(v.claims ?? "")}</td><td class="${v.covered ? "s-ok" : "s-empty"}">${v.covered ? "yes" : "thin"}</td></tr>`).join("")}</table>` : `<p class="muted small">Computed during gap analysis.</p>`}
        <h3>Search providers in this run (from the search log)</h3>${Object.entries(d.providers || {}).map(([k, v]) => `<div class="small"><b>${esc(k)}</b> ${Object.entries(v).map(([st, n]) => `<span class="chip s-${esc(st)}">${esc(st)} ${esc(n)}</span>`).join("")}</div>`).join("") || `<p class="muted small">No searches yet.</p>`}
        ${p.provider_availability?.unconfigured ? `<h3>Not searched (not configured)</h3>${Object.entries(p.provider_availability.unconfigured).map(([k, v]) => `<div class="small muted">${esc(k)}: ${esc(v)}</div>`).join("")}` : ""}
        ${p.local_model_unavailable ? `<p class="small">Local model: ${esc(p.local_model_unavailable)}</p>` : ""}
        ${rounds(p.dynamic_agents).length ? `<h3>Dynamic specialists</h3>${rounds(p.dynamic_agents).map((a) => `<div class="small">• round ${esc(a.round)}: ${esc(a.name || a.id)} — angle “${esc(a.angle || "")}”</div>`).join("")}` : ""}</div>
    </div>`;
    const btn = $("#addangle");
    if (btn) btn.onclick = async () => { const v = $("#angle").value.trim(); if (!v) return; await api(`/api/runs/${encodeURIComponent(runId)}/angles`, { method: "POST", body: JSON.stringify({ angle: v }) }); $("#angle").value = ""; btn.textContent = "Added — used in the next follow-up round"; };
  },

  async agents(body, runId) {
    const ag = await api(`/api/runs/${encodeURIComponent(runId)}/agents`);
    if (!ag.length) { body.innerHTML = `<p class="muted">No agent has started yet.</p>`; return; }
    body.innerHTML = `<div class="grid g4" style="grid-template-columns:repeat(auto-fill,minmax(280px,1fr))">${ag.sort((a, b) => (a.number || 99) - (b.number || 99)).map((a) => `
      <div class="agent"><div class="row" style="justify-content:space-between"><span class="name">${a.number ? esc(a.number) + ". " : ""}${esc(a.name || a.agent_id)} ${a.dynamic ? `<span class="chip">dynamic</span>` : ""}</span><span class="s-${esc(a.status)} small">${esc(a.status)}</span></div>
        <div class="meta">${esc(a.current_task || "")}</div>
        <div class="bar" style="margin:6px 0"><span style="width:${Math.round((a.progress || 0) * 100)}%"></span></div>
        <div class="meta">sources ${esc(a.sources_found)} · claims ${esc(a.claims_extracted)} · errors ${esc(a.errors)} · ${esc(Math.round(a.elapsed_seconds || 0))}s</div>
        ${a.current_query ? `<div class="meta">last query: “${esc(a.current_query)}”</div>` : ""}
        ${a.objective ? `<div class="meta">objective: ${esc(a.objective)}</div>` : ""}
        ${a.last_error ? `<div class="meta err">${esc(a.last_error)}</div>` : ""}
        <div class="meta">last activity ${esc(short(a.last_activity))}</div></div>`).join("")}</div>`;
  },

  async activity(body, runId, d, events) {
    if (!events.length) events.push(...(await api(`/api/runs/${encodeURIComponent(runId)}/events?limit=400`)));
    body.innerHTML = `<div class="card"><div class="row" style="justify-content:space-between"><h2>Live activity</h2><span class="small muted">recorded events only · ${events.length} shown</span></div><div class="feed" id="feed">${events.map(feedLine).join("")}</div></div>`;
    const f = $("#feed"); f.scrollTop = f.scrollHeight;
  },

  async sources(body, runId) {
    const src = await api(`/api/runs/${encodeURIComponent(runId)}/sources`);
    body.innerHTML = `<div class="card"><div class="row"><h2 style="flex:1">Sources (${src.length})</h2><input type="text" id="q" placeholder="filter" style="max-width:240px"></div>
      <div class="scroll"><table id="t"><tr><th>Title</th><th>Type</th><th class="num">Year</th><th>Text</th><th class="num">Reliability</th><th>Found by</th></tr>
      ${src.map((s) => { const u = safeUrl(s.url); return `<tr data-k="${esc((s.title + " " + s.domain + " " + s.pub_type).toLowerCase())}"><td>${u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(s.title || s.url)}</a>` : esc(s.title)}
        <div class="muted small">${esc(s.domain || "")} ${s.doi ? "· doi:" + esc(s.doi) : ""} ${s.venue ? "· " + esc(s.venue) : ""} ${s.reused_from ? "· reused from memory" : ""}</div></td>
        <td class="small">${esc(s.pub_type || s.result_type)}</td><td class="num">${esc(s.year || "")}</td><td class="small">${esc(s.full_text_status || "")}</td>
        <td class="num">${esc(s.reliability.score ?? "")}</td><td class="small">${[...new Set(s.hits.map((h) => h.provider + "/" + (h.agent_id || "")))].map((x) => `<span class="chip">${esc(x)}</span>`).join("")}</td></tr>`; }).join("")}</table></div></div>`;
    $("#q").oninput = (e) => { const v = e.target.value.toLowerCase(); body.querySelectorAll("tr[data-k]").forEach((r) => (r.style.display = r.dataset.k.includes(v) ? "" : "none")); };
  },

  async claims(body, runId) {
    const cl = await api(`/api/runs/${encodeURIComponent(runId)}/claims`);
    const statuses = [...new Set(cl.map((c) => c.verification))];
    body.innerHTML = `<div class="card"><div class="row"><h2 style="flex:1">Claims (${cl.length})</h2>
      <select id="vf" style="max-width:220px"><option value="">all statuses</option>${statuses.map((s) => `<option>${esc(s)}</option>`).join("")}</select><input type="text" id="q" placeholder="filter" style="max-width:240px"></div>
      <div class="scroll"><table><tr><th>Claim</th><th>Status</th><th class="num">Conf.</th><th>Angle</th><th>Location</th><th>Agent</th></tr>
      ${cl.sort((a, b) => (b.importance || 0) - (a.importance || 0)).map((c) => `<tr data-v="${esc(c.verification)}" data-k="${esc(c.text.toLowerCase())}"><td>${esc(c.text)}<div class="muted small">${esc(c.id)} · ${esc(c.polarity)} ${c.hedged ? "· hedged" : ""} ${c.study_design ? "· " + esc(c.study_design) : ""} ${c.geography ? "· " + esc(c.geography) : ""}</div></td>
        <td class="v-${esc(c.verification)} small">${esc(c.verification)}</td><td class="num">${esc(c.confidence?.toFixed ? c.confidence.toFixed(2) : c.confidence)}</td><td class="small">${esc(c.angle || "")}</td>
        <td class="small">${c.page ? "p." + esc(c.page) : ""} ${esc(c.section || "")}</td><td class="small">${esc(c.agent_id || "")}</td></tr>`).join("")}</table></div></div>`;
    const apply = () => { const v = $("#vf").value, q = $("#q").value.toLowerCase(); body.querySelectorAll("tr[data-k]").forEach((r) => (r.style.display = (!v || r.dataset.v === v) && r.dataset.k.includes(q) ? "" : "none")); };
    $("#vf").onchange = apply; $("#q").oninput = apply;
  },

  async contradictions(body, runId) {
    const [ct, debates] = await Promise.all([api(`/api/runs/${encodeURIComponent(runId)}/contradictions`), api(`/api/runs/${encodeURIComponent(runId)}/debates`)]);
    body.innerHTML = `<div class="card"><h2>Disagreements (${ct.length})</h2>${ct.length ? `<div class="scroll"><table><tr><th>Claim A</th><th>Claim B</th><th>Category</th><th>Severity</th><th>Genuine?</th><th>Resolution</th></tr>
      ${ct.map((c) => `<tr><td class="small">${esc(c.text_a)}<div class="muted">${esc(c.claim_a)}</div></td><td class="small">${esc(c.text_b)}<div class="muted">${esc(c.claim_b)}</div></td><td>${esc(c.category)}</td><td>${esc(c.severity)}</td><td>${esc(c.genuine)}</td><td class="small">${esc(c.resolution || "")}</td></tr>`).join("")}</table></div>` : `<p class="muted">No disagreements detected (yet).</p>`}</div>
      <div class="card" style="margin-top:14px"><h2>Cross-agent courtroom (${debates.length} statements)</h2><div class="scroll"><table class="small"><tr><th>Stage</th><th>Agent</th><th>Subject</th><th>Position</th></tr>
      ${debates.map((x) => `<tr><td>${esc(x.stage)}. ${esc(x.stage_name)}</td><td>${esc(x.agent_id)}</td><td>${esc(x.subject)}</td><td>${esc(x.position)}</td></tr>`).join("")}</table></div></div>`;
  },

  async searches(body, runId) {
    const s = await api(`/api/runs/${encodeURIComponent(runId)}/searches`);
    body.innerHTML = `<div class="card"><h2>Search log (${s.length})</h2><div class="scroll"><table class="small"><tr><th>Time</th><th>Agent</th><th>Provider</th><th>Query</th><th>Status</th><th class="num">Results</th><th class="num">New</th><th>Note</th></tr>
      ${s.map((x) => `<tr><td>${esc(short(x.ts))}</td><td>${esc(x.agent_id)}</td><td>${esc(x.provider)}</td><td>${esc(x.query)}</td><td class="s-${esc(x.status)}">${esc(x.status)}${x.cached ? " (cache)" : ""}</td><td class="num">${esc(x.n_results)}</td><td class="num">${esc(x.new_sources)}</td><td class="muted">${esc(x.error || "")}</td></tr>`).join("")}</table></div></div>`;
  },

  async reports(body, runId) {
    const reps = await api(`/api/runs/${encodeURIComponent(runId)}/reports`);
    body.innerHTML = `<div class="card"><div class="row" style="justify-content:space-between"><h2>Reports &amp; datasets</h2>
      <div class="row"><button id="regen">Regenerate all formats</button><span id="rmsg" class="small"></span></div></div>
      ${reps.length ? `<table><tr><th>File</th><th>Kind</th><th>Format</th><th>Created</th></tr>${reps.map((r) => `<tr><td>${r.exists ? `<a href="/api/runs/${encodeURIComponent(runId)}/reports/${encodeURIComponent(r.name)}" target="_blank">${esc(r.name)}</a>` : esc(r.name) + " (missing)"}</td><td>${esc(r.kind)}</td><td>${esc(r.format)}</td><td class="small">${fmtTime(r.created_at)}</td></tr>`).join("")}</table>` : `<p class="muted">Reports are written in the synthesis wave. You can also generate them now from the data collected so far.</p>`}</div>`;
    $("#regen").onclick = async () => { $("#rmsg").textContent = "Generating…"; try { const r = await api(`/api/runs/${encodeURIComponent(runId)}/export`, { method: "POST", body: "{}" }); $("#rmsg").textContent = `${r.files.length} files written`; setTimeout(() => RENDER.reports(body, runId), 800); } catch (e) { $("#rmsg").innerHTML = `<span class="err">${esc(e.message)}</span>`; } };
  },

  async graph(body, runId) {
    const g = await api(`/api/runs/${encodeURIComponent(runId)}/graph?limit=220`);
    const COLORS = { source: "#2f6fde", claim: "#1f8a4c", angle: "#b7791f", organization: "#8e44ad", geography: "#c2362f", person: "#d35400", concept: "#16a085" };
    const col = (t) => COLORS[t] || "#7f8c8d";
    const types = [...new Set(g.nodes.map((n) => n.type))];
    body.innerHTML = `<div class="card"><div class="row" style="justify-content:space-between"><h2>Knowledge graph · ${g.nodes.length} nodes · ${g.edges.length} edges</h2>
      <div class="legend">${types.map((t) => `<span><i style="background:${col(t)}"></i>${esc(t)}</span>`).join("")}</div></div>
      <canvas id="graph"></canvas><div id="ginfo" class="small" style="margin-top:8px">Click a node for details. Drag to move nodes.</div></div>`;
    if (!g.nodes.length) { $("#ginfo").textContent = "The graph is built during the analysis wave."; return; }
    const cv = $("#graph"), ctx = cv.getContext("2d"), dpr = devicePixelRatio || 1;
    const W = cv.clientWidth, H = cv.clientHeight; cv.width = W * dpr; cv.height = H * dpr; ctx.scale(dpr, dpr);
    const idx = new Map(g.nodes.map((n, i) => [n.id, i]));
    const N = g.nodes.map((n, i) => ({ ...n, x: W / 2 + Math.cos(i) * (100 + i), y: H / 2 + Math.sin(i) * (100 + i), vx: 0, vy: 0, deg: 0 }));
    const E = g.edges.map((e) => ({ ...e, a: idx.get(e.source), b: idx.get(e.target) })).filter((e) => e.a != null && e.b != null);
    E.forEach((e) => { N[e.a].deg++; N[e.b].deg++; });
    let alpha = 1, drag = null, sel = null, raf;
    function tick() {
      for (let i = 0; i < N.length; i++) for (let j = i + 1; j < N.length; j++) {
        const a = N[i], b = N[j]; let dx = b.x - a.x, dy = b.y - a.y, d2 = dx * dx + dy * dy + 0.01;
        if (d2 > 90000) continue; const f = (900 / d2) * alpha, d = Math.sqrt(d2); dx /= d; dy /= d;
        a.vx -= dx * f; a.vy -= dy * f; b.vx += dx * f; b.vy += dy * f;
      }
      E.forEach((e) => { const a = N[e.a], b = N[e.b], dx = b.x - a.x, dy = b.y - a.y, d = Math.sqrt(dx * dx + dy * dy) || 1, f = (d - 70) * 0.02 * alpha;
        a.vx += (dx / d) * f; a.vy += (dy / d) * f; b.vx -= (dx / d) * f; b.vy -= (dy / d) * f; });
      N.forEach((n) => { if (n === drag) return; n.vx += (W / 2 - n.x) * 0.002 * alpha; n.vy += (H / 2 - n.y) * 0.002 * alpha; n.vx *= 0.82; n.vy *= 0.82; n.x = Math.max(8, Math.min(W - 8, n.x + n.vx)); n.y = Math.max(8, Math.min(H - 8, n.y + n.vy)); });
      alpha = Math.max(0.02, alpha * 0.985);
    }
    const dark = () => root.classList.contains("dark");
    function draw() {
      ctx.clearRect(0, 0, W, H);
      ctx.strokeStyle = dark() ? "rgba(255,255,255,.12)" : "rgba(0,0,0,.12)"; ctx.lineWidth = 1;
      E.forEach((e) => { const hi = sel && (N[e.a] === sel || N[e.b] === sel); ctx.strokeStyle = hi ? (dark() ? "#fff" : "#000") : (dark() ? "rgba(255,255,255,.12)" : "rgba(0,0,0,.12)");
        ctx.beginPath(); ctx.moveTo(N[e.a].x, N[e.a].y); ctx.lineTo(N[e.b].x, N[e.b].y); ctx.stroke(); });
      N.forEach((n) => { const r = 3 + Math.min(9, Math.sqrt(n.deg) * 1.6); ctx.fillStyle = col(n.type); ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, 7); ctx.fill();
        if (n === sel || n.deg > 6) { ctx.fillStyle = dark() ? "#e6e9ee" : "#1b1f24"; ctx.font = "11px sans-serif"; ctx.fillText(n.label.slice(0, 40), n.x + r + 2, n.y + 3); } });
    }
    function loop() { tick(); draw(); raf = requestAnimationFrame(loop); }
    loop(); onLeave(() => cancelAnimationFrame(raf));
    const pick = (ev) => { const b = cv.getBoundingClientRect(), x = ev.clientX - b.left, y = ev.clientY - b.top; return N.find((n) => (n.x - x) ** 2 + (n.y - y) ** 2 < 100); };
    cv.onmousedown = (ev) => { drag = pick(ev); if (drag) { sel = drag; alpha = Math.max(alpha, 0.3); showInfo(sel); } };
    cv.onmousemove = (ev) => { if (!drag) return; const b = cv.getBoundingClientRect(); drag.x = ev.clientX - b.left; drag.y = ev.clientY - b.top; drag.vx = drag.vy = 0; };
    addEventListener("mouseup", () => (drag = null));
    function showInfo(n) {
      const rels = E.filter((e) => N[e.a] === n || N[e.b] === n).slice(0, 12).map((e) => { const o = N[e.a] === n ? N[e.b] : N[e.a]; return `<span class="chip">${esc(e.type)} → ${esc(o.label.slice(0, 50))}</span>`; }).join("");
      const u = safeUrl(n.url);
      $("#ginfo").innerHTML = `<b>${esc(n.label)}</b> <span class="chip">${esc(n.type)}</span> ${n.verification ? `<span class="v-${esc(n.verification)}">${esc(n.verification)}</span>` : ""} ${u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">open source</a>` : ""}<div>${rels}</div>`;
    }
  },
};

api("/api/health").then((h) => ($("#version").textContent = "v" + h.version)).catch(() => {});
route();
