"""HTML for the live demo page (kept in Python so hosting bundles always include it)."""

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>saas-sync: live connector demo</title>
<style>
  :root {
    --bg: #f7f7f5; --card: #fff; --ink: #1d1d1b; --muted: #6b6b66; --line: #e4e3df;
    --accent: #2f5bd3; --accent-soft: #eaf0fd; --ok: #1f7a4d; --ok-soft: #e6f4ec;
    --bad: #b3261e; --bad-soft: #fbeaea; --warn: #8a5a00; --warn-soft: #fdf3dc;
    --mono: ui-monospace, "SF Mono", "Cascadia Code", Consolas, monospace;
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--ink);
         font: 15px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
  main { max-width: 1060px; margin: 0 auto; padding: 40px 20px 80px; }
  h1 { font-size: 28px; margin: 0 0 6px; letter-spacing: -0.01em; }
  h2 { font-size: 17px; margin: 0 0 14px; }
  .lede { color: var(--muted); margin: 0 0 22px; max-width: 760px; }
  .pipeline { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-bottom: 26px;
              font: 12.5px var(--mono); color: var(--muted); }
  .pipeline span.box { background: var(--card); border: 1px solid var(--line); border-radius: 6px; padding: 5px 9px; color: var(--ink); }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 22px; margin-bottom: 18px; }
  form { display: grid; grid-template-columns: 1fr auto auto; gap: 16px 18px; align-items: end; }
  label.field { display: flex; flex-direction: column; gap: 6px; font-size: 13px; font-weight: 600; }
  input[type=text], select { font: 14px var(--mono); padding: 9px 11px; border: 1px solid var(--line);
                             border-radius: 7px; background: #fff; color: var(--ink); min-width: 0; }
  input[type=text]:focus, select:focus { outline: 2px solid var(--accent); outline-offset: -1px; }
  .streams { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 8px 18px; font-size: 14px; }
  .streams b { font-size: 13px; margin-right: 4px; }
  button { font: 600 14px system-ui, sans-serif; background: var(--accent); color: #fff; border: 0;
           border-radius: 7px; padding: 10px 18px; cursor: pointer; }
  button:disabled { opacity: .55; cursor: progress; }
  .hint { font-size: 12.5px; color: var(--muted); margin-top: 12px; }
  .status { margin: 0 0 18px; padding: 12px 14px; border-radius: 8px; font-size: 14px; display: none; }
  .status.show { display: block; }
  .status.info { background: var(--accent-soft); }
  .status.err { background: var(--bad-soft); color: var(--bad); }
  .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-bottom: 18px; }
  .stat { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; }
  .stat .n { font-size: 26px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .stat .l { font-size: 12.5px; color: var(--muted); }
  .runs { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
  .runs .card { margin: 0; }
  .sub { font-size: 13px; color: var(--muted); margin: -8px 0 12px; }
  .scroll { overflow-x: auto; }
  table { border-collapse: collapse; width: 100%; font-size: 13px; }
  th, td { text-align: left; padding: 7px 8px; border-bottom: 1px solid var(--line); white-space: nowrap; }
  th { font-size: 12px; color: var(--muted); font-weight: 600; }
  td.num { text-align: right; font-variant-numeric: tabular-nums; }
  td.mono, pre { font-family: var(--mono); font-size: 12px; }
  td.clip { max-width: 280px; overflow: hidden; text-overflow: ellipsis; }
  .pill { display: inline-block; font-size: 11.5px; font-weight: 600; padding: 1px 8px; border-radius: 99px; }
  .pill.ok { background: var(--ok-soft); color: var(--ok); }
  .pill.bad { background: var(--bad-soft); color: var(--bad); }
  .pill.warn { background: var(--warn-soft); color: var(--warn); }
  .err-line { color: var(--bad); font-size: 12px; white-space: normal; }
  pre { background: var(--bg); border: 1px solid var(--line); border-radius: 8px; padding: 12px; margin: 0; overflow-x: auto; }
  .tabs { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px; }
  .tabs button { background: var(--bg); color: var(--ink); border: 1px solid var(--line); font-weight: 500; padding: 6px 12px; }
  .tabs button[aria-selected=true] { background: var(--ink); color: #fff; border-color: var(--ink); }
  #results { display: none; }
  footer { margin-top: 30px; font-size: 13px; color: var(--muted); }
  a { color: var(--accent); }
  @media (max-width: 760px) { form { grid-template-columns: 1fr; } .runs { grid-template-columns: 1fr; } }
</style>
</head>
<body>
<main>
  <h1>saas-sync: live connector demo</h1>
  <p class="lede">A Python ELT connector that pulls data from the GitHub REST API into a database.
    Enter a public repo and it runs a <b>real sync</b>, then runs it <b>again</b>: the second run uses the saved
    cursors, so it only fetches what changed. It handles pagination, rate limits and retries, and runs the
    streams concurrently.</p>

  <div class="pipeline" aria-label="Pipeline">
    <span class="box">GitHub REST API</span>→<span class="box">ApiClient · auth, retries, rate limits</span>→<span class="box">Streams · schema</span>→<span class="box">SyncEngine · threads, cursors</span>→<span class="box">SQLite / Postgres · upserts</span>
  </div>

  <section class="card">
    <form id="form">
      <label class="field">Repositories (owner/name, up to 3, comma-separated)
        <input type="text" id="repos" value="pallets/click, psf/requests" autocomplete="off" spellcheck="false">
      </label>
      <label class="field">History
        <select id="days">
          <option value="7">last 7 days</option>
          <option value="30" selected>last 30 days</option>
          <option value="90">last 90 days</option>
        </select>
      </label>
      <button type="submit" id="run">Run live sync</button>
      <div class="streams" id="streams"><b>Streams:</b></div>
    </form>
    <p class="hint" id="conn">Checking GitHub connection…</p>
  </section>

  <div class="status" id="status" role="status"></div>

  <div id="results">
    <div class="stats" id="stats"></div>
    <div class="runs">
      <section class="card"><h2>Run 1: initial sync</h2><p class="sub" id="sub0"></p><div class="scroll" id="run0"></div></section>
      <section class="card"><h2>Run 2: incremental re-sync</h2><p class="sub" id="sub1"></p><div class="scroll" id="run1"></div></section>
    </div>
    <section class="card" style="margin-top:18px">
      <h2>Loaded data (latest rows)</h2>
      <div class="tabs" id="tabs" role="tablist"></div>
      <div class="scroll" id="sample"></div>
    </section>
    <section class="card">
      <h2>Saved state (state.json)</h2>
      <p class="sub">The highest cursor per stream, saved only after every record was written. The next run starts from here.</p>
      <pre id="state"></pre>
    </section>
  </div>

  <footer>Each demo run writes to a temporary SQLite database that is deleted afterwards, and is capped at
    <span id="cap">300</span> records per stream. Source code, 60+ tests and CI: see the project's GitHub repository.</footer>
</main>

<script>
const STREAMS = ["repositories", "issues", "pull_requests", "commits"];
const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const short = (ts) => ts ? ts.replace("T", " ").replace("Z", "") : "-";

STREAMS.forEach((s) => {
  const l = document.createElement("label");
  l.innerHTML = `<input type="checkbox" value="${s}" checked> ${s.replace("_", " ")}`;
  $("streams").appendChild(l);
});

fetch("/api/check").then((r) => r.ok ? r.json() : r.json().then((e) => Promise.reject(e.detail)))
  .then((c) => { $("conn").textContent = `Connected to GitHub (${c.auth}) · ${c.remaining}/${c.limit} API requests left this hour.`; })
  .catch((e) => { $("conn").textContent = `GitHub connection check failed: ${e}`; });

function status(kind, html) {
  const el = $("status");
  el.className = `status show ${kind}`;
  el.innerHTML = html;
}

function runTable(run) {
  const rows = run.results.map((r) => {
    const pill = r.error ? '<span class="pill bad">failed</span>'
      : r.truncated ? '<span class="pill warn">capped</span>' : '<span class="pill ok">ok</span>';
    const err = r.error ? `<tr><td colspan="4" class="err-line">${esc(r.error)}</td></tr>` : "";
    return `<tr><td class="mono">${esc(r.key)}</td><td>${pill}</td><td class="num">${r.records}</td>
      <td class="num">${r.seconds}s</td></tr>${err}`;
  }).join("");
  return `<table><thead><tr><th>stream</th><th>status</th><th style="text-align:right">records</th>
    <th style="text-align:right">time</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function showSample(name, samples) {
  document.querySelectorAll("#tabs button").forEach((b) => b.setAttribute("aria-selected", b.dataset.name === name));
  const s = samples[name];
  const head = s.columns.map((c) => `<th>${esc(c)}</th>`).join("");
  const body = s.rows.map((row) => "<tr>" + row.map((v) => {
    const isUrl = typeof v === "string" && v.startsWith("https://github.com/");
    return `<td class="clip">${isUrl ? `<a href="${esc(v)}" target="_blank" rel="noopener">open</a>` : esc(v)}</td>`;
  }).join("") + "</tr>").join("");
  $("sample").innerHTML = `<p class="sub">${s.total} rows in table <code>${esc(name)}</code>, showing the latest ${s.rows.length}.</p>
    <table><thead><tr>${head}</tr></thead><tbody>${body || '<tr><td>No rows in this window.</td></tr>'}</tbody></table>`;
}

function render(data) {
  const [a, b] = data.runs;
  const sum = (run) => run.results.reduce((n, r) => n + r.records, 0);
  const failed = a.results.filter((r) => r.error).length;
  const secs = (run) => Math.max(0, ...run.results.map((r) => r.seconds));
  $("stats").innerHTML = [
    [sum(a), "records loaded, run 1"],
    [sum(b), "records re-fetched, run 2"],
    [`${a.api_requests} → ${b.api_requests}`, "API requests, run 1 → 2"],
    [`${secs(a).toFixed(1)}s`, `wall time, ${a.results.length} streams in parallel`],
    [data.rate_limit_remaining ?? "-", "GitHub requests left this hour"],
  ].map(([n, l]) => `<div class="stat"><div class="n">${esc(n)}</div><div class="l">${esc(l)}</div></div>`).join("");
  $("sub0").textContent = `From ${short(data.start_date)} UTC, no saved cursors yet.`;
  $("sub1").textContent = "Starts at each stream's saved cursor. GitHub's `since` filter is inclusive, so the boundary record comes back and is upserted, not duplicated.";
  $("run0").innerHTML = runTable(a);
  $("run1").innerHTML = runTable(b);
  $("state").textContent = JSON.stringify(data.state, null, 2) || "{}";
  $("cap").textContent = data.max_records_per_stream;
  const names = Object.keys(data.samples);
  $("tabs").innerHTML = names.map((n) => `<button type="button" role="tab" data-name="${n}">${n.replace("_", " ")}</button>`).join("");
  document.querySelectorAll("#tabs button").forEach((btn) => btn.onclick = () => showSample(btn.dataset.name, data.samples));
  if (names.length) showSample(names.includes("issues") ? "issues" : names[0], data.samples);
  $("results").style.display = "block";
  status(failed ? "err" : "info", failed
    ? `${failed} stream(s) failed. The others finished anyway, because each stream is isolated. Details are in the table below.`
    : `Done. Run 1 loaded <b>${sum(a)}</b> records; run 2 re-fetched only <b>${sum(b)}</b>, using the saved cursors.`);
}

$("form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const repos = $("repos").value.split(",").map((s) => s.trim()).filter(Boolean);
  const streams = [...document.querySelectorAll("#streams input:checked")].map((i) => i.value);
  if (!streams.length) return status("err", "Pick at least one stream.");
  $("run").disabled = true;
  status("info", "Syncing… both runs usually take a few seconds.");
  try {
    const res = await fetch("/api/sync", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ repos, streams, days: Number($("days").value) }) });
    const data = await res.json();
    if (!res.ok) {
      const d = data.detail;
      throw new Error(Array.isArray(d) ? d.map((e) => e.msg).join("; ") : d || res.statusText);
    }
    render(data);
  } catch (e) {
    status("err", esc(e.message));
  } finally {
    $("run").disabled = false;
  }
});
</script>
</body>
</html>
"""
