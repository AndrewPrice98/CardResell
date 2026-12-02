// Card Flip Finder front end
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const usd = v => v == null ? "–" : (v < 0 ? "-$" : "$") + Math.abs(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const pct = v => v == null ? "–" : (v > 0 ? "+" : "") + v.toFixed(1) + "%";
const cls = v => v == null ? "" : v > 0 ? "pos" : v < 0 ? "neg" : "";
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let categories = [];
let category = null;   // pokemon | magic | ... | nfl | baseball | custom
let jobId = null;
let pollTimer = null;
let results = [];
let sortKey = "score", sortAsc = false;
let openRows = new Set();

// ---------- category picking ----------
async function init() {
  categories = await (await fetch("/api/categories")).json();
  const tcg = categories.filter(c => c.group === "TCG");
  $("#tcgGames").innerHTML = tcg.map(c => `<button type="button" class="cat" data-cat="${c.key}">${esc(c.label)}</button>`).join("");

  $$("#groups .cat").forEach(b => b.addEventListener("click", () => pickGroup(b.dataset.group)));
  $$("#tcgGames .cat").forEach(b => b.addEventListener("click", () => pickCategory(b.dataset.cat)));
  $("#setFilter").addEventListener("input", filterSets);
  $("#scanBtn").addEventListener("click", startScan);
  $("#stopBtn").addEventListener("click", () => jobId && fetch(`/api/scan/${jobId}/stop`, { method: "POST" }));
  $("#query").addEventListener("input", updateScanButton);
  $$("#results th[data-sort]").forEach(th => th.addEventListener("click", () => {
    const k = th.dataset.sort;
    if (sortKey === k) sortAsc = !sortAsc; else { sortKey = k; sortAsc = k === "title" || k === "best_company"; }
    renderResults();
  }));
  ["#minProfit"].forEach(s => $(s).addEventListener("input", renderResults));
  $$(".co").forEach(c => c.addEventListener("change", renderResults));
  $("#settingsBtn").addEventListener("click", openSettings);
  $("#settingsForm").addEventListener("submit", saveSettings);
}

function pickGroup(group) {
  $$("#groups .cat").forEach(b => b.classList.toggle("active", b.dataset.group === group));
  $("#tcgGames").classList.toggle("hidden", group !== "TCG");
  $("#customBox").classList.toggle("hidden", group !== "custom");
  if (group === "TCG") {
    category = null;
    $$("#tcgGames .cat").forEach(b => b.classList.remove("active"));
    $("#setsBox").classList.add("hidden");
    updateScanButton();
  } else if (group === "custom") {
    category = "custom";
    $("#setsBox").classList.add("hidden");
    updateScanButton();
    $("#query").focus();
  } else {
    pickCategory(group);
  }
}

async function pickCategory(key) {
  category = key;
  $$("#tcgGames .cat").forEach(b => b.classList.toggle("active", b.dataset.cat === key));
  updateScanButton();
  $("#setsBox").classList.remove("hidden");
  $("#sets").innerHTML = `<span class="muted small">Loading sets…</span>`;
  $("#setsNote").textContent = "";
  const data = await (await fetch(`/api/sets?category=${key}`)).json();
  if (category !== key) return;
  if (data.error) {
    $("#sets").innerHTML = `<span class="neg small">${esc(data.error)}</span>`;
    $("#setsNote").textContent = "The scan will try the most popular sets anyway.";
    return;
  }
  const n = data.default_count || 5;
  $("#sets").innerHTML = data.sets.map((s, i) => `
    <label class="check" data-name="${esc(s.name.toLowerCase())}">
      <input type="checkbox" value="${esc(s.url)}" ${i < n && s.popular ? "checked" : ""}>
      ${esc(s.name)} ${s.popular ? '<span class="tag">popular</span>' : ""}
    </label>`).join("");
  $("#setsNote").textContent = `Top ${n} most popular sets selected. Tick any others you want.`;
  $$("#sets input").forEach(i => i.addEventListener("change", updateScanButton));
  updateScanButton();
}

function filterSets() {
  const q = $("#setFilter").value.toLowerCase();
  $$("#sets label").forEach(l => l.classList.toggle("hidden", q && !l.dataset.name.includes(q)));
}

function updateScanButton() {
  let ok = !!category, hint = "";
  if (!category) hint = "Pick a category first.";
  else if (category === "custom" && !$("#query").value.trim()) { ok = false; hint = "Type a search."; }
  $("#scanBtn").disabled = !ok || !!pollTimer;
  $("#pickHint").textContent = hint;
}

// ---------- scanning ----------
async function startScan() {
  const body = {
    category,
    sets: $$("#sets input:checked").map(i => i.value),
    query: $("#query").value,
    search_site: $("#searchSite").value,
    min_raw: $("#minRaw").value,
    max_raw: $("#maxRaw").value,
    companies: $$(".co:checked").map(c => c.value),
  };
  results = []; openRows.clear(); renderResults();
  $("#pickPanel").classList.add("hidden");
  $("#error").classList.add("hidden");
  $("#progress").classList.remove("hidden");
  $("#stopBtn").classList.remove("hidden");
  $("#csvLink").classList.add("hidden");
  $("#barFill").style.width = "0";
  const r = await (await fetch("/api/scan", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })).json();
  jobId = r.id;
  pollTimer = setInterval(poll, 1200);
  updateScanButton();
  poll();
}

async function poll() {
  if (!jobId) return;
  const j = await (await fetch(`/api/scan/${jobId}`)).json();
  $("#stage").textContent = j.stage;
  $("#count").textContent = j.total ? `${j.done} / ${j.total} cards checked` : "";
  $("#barFill").style.width = j.total ? `${(j.done / j.total) * 100}%` : "5%";
  $("#log").textContent = j.log.join("\n");
  if (j.results.length !== results.length || j.status !== "running") {
    results = j.results;
    renderResults();
  }
  if (j.status !== "running") {
    clearInterval(pollTimer); pollTimer = null;
    $("#stopBtn").classList.add("hidden");
    if (j.error) { $("#error").textContent = j.error; $("#error").classList.remove("hidden"); }
    renderPick(j.recommendation);
    if (results.length) { $("#csvLink").href = `/api/scan/${jobId}/csv`; $("#csvLink").classList.remove("hidden"); }
    $("#barFill").style.width = "100%";
    updateScanButton();
  }
}

// ---------- top pick ----------
function renderPick(r) {
  const el = $("#pickPanel");
  if (!r) { el.classList.add("hidden"); return; }
  if (!r.title) {
    el.innerHTML = `<div class="pick-label">Top pick</div><p class="summary">${esc(r.summary)}</p>`;
    el.classList.remove("hidden");
    return;
  }
  const li = a => a.map(x => `<li>${esc(x)}</li>`).join("");
  el.innerHTML = `
    <div class="pick-head">
      ${r.image ? `<img src="${esc(r.image.replace("/60.jpg", "/240.jpg"))}" onerror="this.src='${esc(r.image)}'" alt="">` : ""}
      <div>
        <div class="pick-label">Top pick: hunt for this card</div>
        <h2>${esc(r.title)}</h2>
        <div class="muted">${esc(r.set)}</div>
        <p class="summary">${esc(r.summary)}</p>
      </div>
    </div>
    <div class="pick-stats">
      <div><span>Typical raw price</span><strong>${usd(r.buy_price)}</strong></div>
      <div><span>Aim to pay under</span><strong>${usd(r.target_price)}</strong></div>
      <div><span>Break-even price</span><strong>${usd(r.breakeven_price)}</strong></div>
      <div><span>Grade with</span><strong>${esc(r.grader)} (${esc(r.top_grade)})</strong></div>
      <div><span>Expected profit</span><strong class="${cls(r.expected_profit)}">${usd(r.expected_profit)}</strong></div>
      <div><span>Return</span><strong class="${cls(r.roi_percent)}">${r.roi_percent?.toFixed(0)}%</strong></div>
    </div>
    <div class="pick-cols">
      <div>
        <h3>Why this card</h3>
        <ul>${li(r.reasons)}</ul>
        ${r.why_not_top_score ? `<p class="small muted">${esc(r.why_not_top_score)}</p>` : ""}
      </div>
      <div>
        ${r.risks.length ? `<h3>Watch out for</h3><ul>${li(r.risks)}</ul>` : ""}
        ${r.runners_up.length ? `<h3>Backup picks</h3><ul>${r.runners_up.map(x => `<li><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a> <span class="muted">(${esc(x.set)})</span>: ${esc(x.note)}</li>`).join("")}</ul>` : ""}
        <p class="links small"><a href="${esc(r.url)}" target="_blank" rel="noopener">Price history</a>
        ${r.ebay_url ? `<a href="${esc(r.ebay_url)}" target="_blank" rel="noopener">Cheapest raw on eBay</a>` : `<a href="https://www.ebay.com/sch/i.html?_nkw=${encodeURIComponent(r.title.replace(/[#\[\]]/g, " ") + " " + r.set)}" target="_blank" rel="noopener">Search eBay</a>`}</p>
      </div>
    </div>`;
  el.classList.remove("hidden");
}

// ---------- results ----------
function bestFor(c) {
  // Best grader among the companies currently ticked
  const allowed = $$(".co:checked").map(x => x.value);
  let best = null, name = null;
  for (const [co, g] of Object.entries(c.grading || {})) {
    if (!allowed.includes(co)) continue;
    if (!best || g.expected_profit > best.expected_profit) { best = g; name = co; }
  }
  return [name, best];
}

function salesPerMonth(c) {
  return c.volume?.psa_10_per_month ?? null;
}

function sortValue(c) {
  const [name, b] = bestFor(c);
  switch (sortKey) {
    case "title": return c.title.toLowerCase();
    case "buy_price": return c.buy_price ?? -1e9;
    case "best_company": return name || "";
    case "top": return b?.top_grade_price ?? -1e9;
    case "expected_profit": return b?.expected_profit ?? -1e9;
    case "roi": return b?.roi_percent ?? -1e9;
    case "profit9": return b?.profit_at_9 ?? -1e9;
    case "trend": return c.trend?.raw_3m ?? -1e9;
    case "trend10": return c.trend?.psa10_3m ?? -1e9;
    case "volume": return salesPerMonth(c) ?? -1;
    default: return c.score ?? 0;
  }
}

function renderResults() {
  const minProfit = parseFloat($("#minProfit").value || "-1e9");
  const rows = results.filter(c => { const [, b] = bestFor(c); return b && b.expected_profit >= minProfit; });
  rows.sort((a, b) => { const x = sortValue(a), y = sortValue(b); return (x < y ? -1 : x > y ? 1 : 0) * (sortAsc ? 1 : -1); });
  $$("#results th").forEach(th => { th.classList.toggle("sorted", th.dataset.sort === sortKey); th.classList.toggle("asc", sortAsc); });
  const hidden = results.length - rows.length;
  $("#resultsNote").textContent = results.length
    ? `${rows.length} cards shown${hidden ? `, ${hidden} hidden by the profit filter or grader choice` : ""}. Click a row for details.`
    : "Results appear here as each card is checked.";

  $("#results tbody").innerHTML = rows.map((c, i) => {
    const [name, b] = bestFor(c);
    const key = c.url;
    const t = c.trend || {};
    const sales = salesPerMonth(c);
    return `
      <tr class="main" data-key="${esc(key)}">
        <td class="num"><span class="score">${c.score ?? 0}</span></td>
        <td><div class="cardcell">${c.image ? `<img src="${esc(c.image)}" alt="" loading="lazy">` : ""}
          <div><div>${esc(c.title)}</div><div class="set">${esc(c.set || "")}</div></div></div></td>
        <td class="num" title="${esc(c.buy_source || "")}">${usd(c.buy_price)}${c.buy_source?.startsWith("Cheapest") ? ' <span class="small muted">eBay</span>' : ""}</td>
        <td>${name || "–"}${b?.fee_needs_quote ? ' <span class="warn small" title="Value is above the top fee tier you set">quote</span>' : ""}</td>
        <td class="num">${usd(b?.top_grade_price)}</td>
        <td class="num ${cls(b?.expected_profit)}"><strong>${usd(b?.expected_profit)}</strong></td>
        <td class="num ${cls(b?.roi_percent)}">${b?.roi_percent == null ? "–" : b.roi_percent.toFixed(0) + "%"}</td>
        <td class="num ${cls(b?.profit_at_9)}">${usd(b?.profit_at_9)}</td>
        <td class="num ${cls(t.raw_3m)}">${pct(t.raw_3m)}</td>
        <td class="num ${cls(t.psa10_3m)}">${pct(t.psa10_3m)}</td>
        <td class="num">${sales == null ? "–" : sales}${c.thin_sales ? ' <span class="warn small" title="Fewer than 1 PSA 10 sale a month: prices and trends are less reliable and it may be slow to sell">thin</span>' : ""}</td>
        <td>${sparkline(c.history)}</td>
      </tr>
      ${openRows.has(key) ? detailRow(c) : ""}`;
  }).join("");
  $$("#results tr.main").forEach(tr => tr.addEventListener("click", e => {
    if (e.target.closest("a")) return;
    const k = tr.dataset.key;
    openRows.has(k) ? openRows.delete(k) : openRows.add(k);
    renderResults();
  }));
}

function detailRow(c) {
  const g = c.grading || {};
  const allowed = $$(".co:checked").map(x => x.value);
  const v = c.volume || {}, e = c.ebay || {}, s = c.ebay_sold || {}, p = c.prices || {};
  const gradeRows = Object.entries(g).filter(([co]) => allowed.includes(co)).map(([co, x]) => `
    <tr><td>${co} <span class="muted">(${x.top_grade || ""})</span></td><td class="num">${usd(x.top_grade_price)}</td><td class="num">${usd(x.grading_fee)}${x.fee_needs_quote ? "*" : ""}</td>
    <td class="num">${usd(x.total_cost)}</td><td class="num ${cls(x.profit_at_10)}">${usd(x.profit_at_10)}</td>
    <td class="num ${cls(x.profit_at_9)}">${usd(x.profit_at_9)}</td><td class="num ${cls(x.expected_profit)}">${usd(x.expected_profit)}</td></tr>`).join("");
  const ebaySearch = `https://www.ebay.com/sch/i.html?_nkw=${encodeURIComponent(c.title.replace(/[#\[\]]/g, " ") + " " + (c.set || ""))}`;
  return `<tr class="detail"><td colspan="12"><div class="detail-grid">
    <div>
      <h3>Profit by grader</h3>
      <table><tr><th>Grader</th><th class="num">Top grade price</th><th class="num">Fee</th><th class="num">Total cost</th><th class="num">At 10</th><th class="num">At 9</th><th class="num">Expected</th></tr>${gradeRows}</table>
      <p class="small muted">Cost = raw buy ${usd(c.buy_price)} (${esc(c.buy_source || "")}) + grading fee + shipping. Sale prices are after selling fees.${Object.values(g).some(x => x.fee_needs_quote) ? " * Above your highest fee tier; ask the grader for a quote." : ""}</p>
    </div>
    <div>
      <h3>Market prices</h3>
      <table>
        <tr><td>Raw (ungraded)</td><td class="num">${usd(p.raw)}</td></tr>
        <tr><td>Grade 9</td><td class="num">${usd(p.grade_9)}</td></tr>
        <tr><td>Grade 9.5 (BGS 9.5)</td><td class="num">${usd(p.grade_9_5)}</td></tr>
        <tr><td>PSA 10</td><td class="num">${usd(p.psa_10)}</td></tr>
        <tr><td>BGS 10 (Pristine, rare)</td><td class="num">${usd(p.bgs_10)}</td></tr>
        <tr><td>CGC 10</td><td class="num">${usd(p.cgc_10)}</td></tr>
        <tr><td>SGC 10</td><td class="num">${usd(p.sgc_10)}</td></tr>
      </table>
      <p class="small muted">Source: ${esc(c.source_prices || "PriceCharting set page")}</p>
    </div>
    <div>
      <h3>Demand and trend</h3>
      <table>
        <tr><td>Raw price, 1 month</td><td class="num ${cls(c.trend?.raw_1m)}">${pct(c.trend?.raw_1m)}</td></tr>
        <tr><td>Raw price, 3 months</td><td class="num ${cls(c.trend?.raw_3m)}">${pct(c.trend?.raw_3m)}</td></tr>
        <tr><td>PSA 10 price, 1 month</td><td class="num ${cls(c.trend?.psa10_1m)}">${pct(c.trend?.psa10_1m)}</td></tr>
        <tr><td>PSA 10 price, 3 months</td><td class="num ${cls(c.trend?.psa10_3m)}">${pct(c.trend?.psa10_3m)}</td></tr>
        <tr><td>Raw sales / month</td><td class="num">${v.raw_per_month ?? "–"}</td></tr>
        <tr><td>PSA 10 sales / month</td><td class="num">${v.psa_10_per_month ?? "–"}</td></tr>
        <tr><td>eBay raw sold, last 30 days</td><td class="num">${s.sold_30d ?? "–"}${s.avg_price ? ` (avg ${usd(s.avg_price)})` : ""}</td></tr>
        <tr><td>eBay raw listings now</td><td class="num">${e.count ?? "–"}${e.lowest ? ` (from ${usd(e.lowest)})` : ""}</td></tr>
      </table>
    </div>
    </div>
    <p class="links small">
      <a href="${esc(c.url)}" target="_blank" rel="noopener">Price history page</a>
      ${e.lowest_url ? `<a href="${esc(e.lowest_url)}" target="_blank" rel="noopener">Cheapest raw on eBay</a>` : `<a href="${esc(ebaySearch)}" target="_blank" rel="noopener">Search eBay</a>`}
      ${s.url ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">eBay sold listings</a>` : ""}
    </p>
  </td></tr>`;
}

function sparkline(hist) {
  const raw = hist?.raw || [], top = hist?.psa_10 || [];
  if (raw.length < 2 && top.length < 2) return '<span class="muted small">–</span>';
  const W = 110, H = 30;
  const line = (pts, color) => {
    if (pts.length < 2) return "";
    const ys = pts.map(p => p[1]); const min = Math.min(...ys), max = Math.max(...ys);
    const d = pts.map((p, i) => `${(i / (pts.length - 1) * (W - 2) + 1).toFixed(1)},${(H - 2 - ((p[1] - min) / ((max - min) || 1)) * (H - 4)).toFixed(1)}`).join(" ");
    return `<polyline fill="none" stroke="${color}" stroke-width="1.5" points="${d}"/>`;
  };
  return `<svg class="spark" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Price history">
    <title>Blue: PSA 10 price. Grey: raw price. Each line scaled on its own, last 24 months.</title>
    ${line(raw, "var(--muted)")}${line(top, "var(--accent)")}</svg>`;
}

// ---------- settings ----------
async function openSettings() {
  const s = await (await fetch("/api/settings")).json();
  const f = $("#settingsForm");
  for (const el of f.elements) {
    if (!el.name || !(el.name in s)) continue;
    if (el.type === "checkbox") el.checked = !!s[el.name];
    else if (el.name === "chance_of_top_grade") el.value = Math.round(s[el.name] * 100);
    else el.value = s[el.name];
  }
  $("#tiers").innerHTML = Object.entries(s.grading_companies).map(([co, c]) => `
    <div class="grid2" data-co="${co}">
      <label class="check"><input type="checkbox" class="tier-on" ${c.enabled ? "checked" : ""}> ${co}</label>
      <label>Fee tiers <input type="text" class="tier-text" value="${c.tiers.map(t => `${t[0]}:${t[1]}`).join(", ")}"></label>
    </div>`).join("");
  $("#settings").showModal();
}

async function saveSettings(ev) {
  if (ev.submitter?.value !== "save") return;
  const f = $("#settingsForm");
  const out = {};
  for (const el of f.elements) {
    if (!el.name) continue;
    if (el.type === "checkbox") out[el.name] = el.checked;
    else if (el.type === "number") out[el.name] = parseFloat(el.value || "0");
    else out[el.name] = el.value.trim();
  }
  out.chance_of_top_grade = Math.min(100, Math.max(0, out.chance_of_top_grade)) / 100;
  out.grading_companies = {};
  $$("#tiers [data-co]").forEach(div => {
    const tiers = $(".tier-text", div).value.split(",").map(p => p.split(":").map(Number))
      .filter(t => t.length === 2 && t.every(n => !isNaN(n)));
    out.grading_companies[div.dataset.co] = { enabled: $(".tier-on", div).checked, tiers };
  });
  await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(out) });
}

init();

// ---------- comps ----------
let comps = null, compsGrade = null;

$$(".mode").forEach(b => b.addEventListener("click", () => {
  $$(".mode").forEach(x => x.classList.toggle("active", x === b));
  $("#flipsView").classList.toggle("hidden", b.dataset.mode !== "flips");
  $("#compsView").classList.toggle("hidden", b.dataset.mode !== "comps");
  if (b.dataset.mode === "comps") $("#compsQuery").focus();
}));

$("#compsForm").addEventListener("submit", async ev => {
  ev.preventDefault();
  const q = $("#compsQuery").value.trim();
  if (!q) return;
  $("#compsResult").classList.add("hidden");
  $("#compsMatches").innerHTML = `<p class="muted small">Searching…</p>`;
  const d = await (await fetch(`/api/comps/search?q=${encodeURIComponent(q)}&where=${$("#compsWhere").value}`)).json();
  const notes = (d.notes || []).map(n => `<p class="warn small">${esc(n)}</p>`).join("");
  if (!d.matches.length) { $("#compsMatches").innerHTML = notes + `<p class="muted">No cards found. Try fewer words, or the card number.</p>`; return; }
  if (d.matches.length === 1) { $("#compsMatches").innerHTML = notes; return loadComps(d.matches[0].url); }
  $("#compsMatches").innerHTML = notes + `<p class="muted small">${d.matches.length} matches. Pick the exact card:</p>
    <div class="match-list">${d.matches.map(m => `
      <button type="button" class="match" data-url="${esc(m.url)}">
        ${m.image ? `<img src="${esc(m.image)}" alt="" loading="lazy">` : ""}
        <span><span>${esc(m.title)}</span><br><span class="set">${esc(m.set || "")}${m.prices?.raw ? ` · raw ${usd(m.prices.raw)}` : ""}${m.prices?.psa_10 ? ` · PSA 10 ${usd(m.prices.psa_10)}` : ""}</span></span>
      </button>`).join("")}</div>`;
  $$("#compsMatches .match").forEach(b => b.addEventListener("click", () => loadComps(b.dataset.url)));
});

async function loadComps(url, fresh = false) {
  const el = $("#compsResult");
  el.classList.remove("hidden");
  el.innerHTML = `<p class="muted">Loading recent sales…</p>`;
  el.scrollIntoView({ behavior: "smooth", block: "start" });
  const d = await (await fetch(`/api/comps?url=${encodeURIComponent(url)}${fresh ? "&fresh=1" : ""}`)).json();
  if (d.error) { el.innerHTML = `<div class="error">${esc(d.error)}</div>`; return; }
  comps = d; comps.url = url;
  compsGrade = (d.grades.find(g => g.grade === "Ungraded") || d.grades[0])?.grade;
  renderComps();
}

function renderComps() {
  const d = comps, c = d.card, b = c.best;
  const el = $("#compsResult");
  const g = d.grades.find(x => x.grade === compsGrade);
  const med = g?.stats.current || 0;
  const live = d.ebay_live?.raw, sold = d.ebay_sold;
  let verdict = "Not enough sales to judge whether grading pays.";
  if (b) {
    verdict = b.expected_profit > 0
      ? `Worth grading: raw at ${usd(c.buy_price)}, grade with ${esc(c.best_company)}. Expected profit ${usd(b.expected_profit)} (${b.roi_percent.toFixed(0)}% return). A ${esc(b.top_grade)} nets ${usd(b.profit_at_10)}; a 9 ${b.profit_at_9 >= 0 ? "still makes" : "loses"} ${usd(Math.abs(b.profit_at_9))}.`
      : `Probably not worth grading: even with ${esc(c.best_company)} the expected result is ${usd(b.expected_profit)} after fees. A ${esc(b.top_grade)} would net ${usd(b.profit_at_10)}.`;
  }
  el.innerHTML = `
    <div class="comp-head">
      ${c.image ? `<img src="${esc(c.image)}" alt="">` : ""}
      <div style="min-width:0">
        <h2>${esc(c.title)}</h2>
        <div class="muted">${esc(c.set || "")}</div>
        <p class="verdict small">${verdict}</p>
        <p class="links small">
          <a href="${esc(comps.url)}" target="_blank" rel="noopener">Price history</a>
          <a href="${esc(d.ebay_sold_search)}" target="_blank" rel="noopener">eBay sold search</a>
          <a href="#" id="compsRefresh">Refresh (skip cache)</a>
        </p>
      </div>
    </div>
    ${(d.notes || []).map(n => `<p class="warn small">${esc(n)}</p>`).join("")}

    <h3>Summary by grade</h3>
    <div class="table-wrap"><table>
      <thead><tr><th>Grade</th><th class="num" title="Median of the last 30 days if there were 3 or more sales, otherwise median of the last 5 sales">Current value</th><th class="num">Median, all listed</th><th class="num">Median, last 30 days</th><th class="num">Low</th><th class="num">High</th><th class="num">Sales listed</th><th class="num">Sold in 30 days</th><th>Last sale</th></tr></thead>
      <tbody>${d.grades.map(x => `
        <tr class="main" data-grade="${esc(x.grade)}"><td>${esc(x.grade)}</td><td class="num"><strong>${usd(x.stats.current)}</strong></td><td class="num">${usd(x.stats.median)}</td>
        <td class="num">${usd(x.stats.median_30d)}</td><td class="num">${usd(x.stats.low)}</td><td class="num">${usd(x.stats.high)}</td>
        <td class="num">${x.stats.count}</td><td class="num">${x.stats.sold_30d}</td><td>${usd(x.stats.last_price)} on ${esc(x.stats.last_date)}</td></tr>`).join("")}
      </tbody></table></div>
    ${live?.count || sold ? `<p class="small">eBay right now: ${live?.count ? `${live.count} raw copies listed, cheapest ${usd(live.lowest)} (<a href="${esc(live.lowest_url)}" target="_blank" rel="noopener">view</a>), median ask ${usd(live.median)}.` : ""}
      ${sold?.sold_30d ? ` ${sold.sold_30d} raw sold on eBay in the last 30 days, median ${usd(sold.median_price)}.` : ""}</p>` : ""}

    <h3>Recent sales</h3>
    <div class="grade-chips">${d.grades.map(x => `<button type="button" class="chip ${x.grade === compsGrade ? "active" : ""}" data-grade="${esc(x.grade)}">${esc(x.grade)} <span class="n">(${x.stats.count})</span></button>`).join("")}</div>
    ${g ? `<div class="table-wrap"><table class="comp-sales">
      <thead><tr><th>Date</th><th>Listing title</th><th class="num">Sold for</th><th>Where</th></tr></thead>
      <tbody>${g.sales.map(s => {
        const odd = med && (s.price < med * 0.4 || s.price > med * 2.5);
        return `<tr class="${odd ? "outlier" : ""}"><td>${esc(s.date)}</td>
          <td class="title">${s.url ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)}</a>` : esc(s.title)}${odd ? ' <span class="warn small" title="Far from the median: possibly a different card, a lot, or a damaged copy">outlier?</span>' : ""}</td>
          <td class="num">${usd(s.price)}</td><td>${esc(s.source)}</td></tr>`;
      }).join("")}</tbody></table></div>
      <p class="small muted">Sales far from the median are faded and marked "outlier?". They may be a different version, a lot, or a damaged copy.</p>` : `<p class="muted">No recorded sales for this card.</p>`}`;
  $$("#compsResult [data-grade]").forEach(x => x.addEventListener("click", () => { compsGrade = x.dataset.grade; renderComps(); }));
  $("#compsRefresh").addEventListener("click", e => { e.preventDefault(); loadComps(comps.url, true); });
}
