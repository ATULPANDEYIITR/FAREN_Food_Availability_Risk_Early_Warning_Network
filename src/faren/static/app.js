"use strict";

const API = "/api/v1";
const state = { observations: [], summary: null, trends: [], toastTimer: null, observationOffset: 0, observationTotal: 0, pageSize: 25, searchTimer: null };
const $ = (selector) => document.querySelector(selector);

function textElement(tag, className, value) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = value ?? "";
  return element;
}

async function request(path, options = {}) {
  const response = await fetch(`${API}${path}`, { ...options, headers: { Accept: "application/json", ...(options.headers || {}) } });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof payload.detail === "string" ? payload.detail : "The request could not be completed.");
  return payload;
}

function formatDate(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(undefined, { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }).format(date);
}
function riskClass(level) { return String(level || "low").toLowerCase(); }
function setMetric(id, value) { const node = $(id); if (node) node.textContent = String(value); }
function showToast(message, isError = false) {
  const toast = $("#toast"); toast.textContent = message; toast.classList.toggle("error", isError); toast.classList.add("visible");
  window.clearTimeout(state.toastTimer); state.toastTimer = window.setTimeout(() => toast.classList.remove("visible"), 3800);
}

function updateStatus(health) {
  const isDemo = health.data_mode === "synthetic-demo"; const isMixed = health.data_mode === "mixed"; const isEmpty = health.data_mode === "empty";
  $("#connection-status").textContent = "Connected"; $(".status-dot").classList.remove("offline"); $("#workspace-indicator").classList.remove("offline");
  $("#data-mode-label").textContent = isEmpty ? "Empty workspace" : isDemo ? "Synthetic demo workspace" : isMixed ? "Mixed-source workspace" : "Operator data workspace";
  $("#data-mode-description").textContent = isEmpty ? "No observations yet. Record the first locally verified supply signal." : isDemo ? "Illustrative records only. No live market feed is connected." : isMixed ? "Synthetic and operator-submitted observations are present." : "Records are operator-submitted and not independently verified.";
  $("#api-version").textContent = `v${health.version}`; $("#workspace-count").textContent = health.observation_count.toLocaleString(); $("#footer-version").textContent = health.version;
}

function renderSummary(summary) {
  setMetric("#metric-observations", summary.observation_count.toLocaleString()); setMetric("#metric-average", summary.average_risk.toFixed(1));
  setMetric("#metric-active", summary.active_alert_count.toLocaleString()); setMetric("#metric-critical", summary.critical_count.toLocaleString());
  $("#average-track").value = Math.max(0, Math.min(100, summary.average_risk));
  $("#average-context").textContent = summary.analysis_truncated ? "Latest " + summary.analyzed_observation_count.toLocaleString() + " analysed" : (summary.average_risk >= 50 ? "Elevated pressure" : "Weighted index");
  $("#active-context").textContent = `${summary.high_count} high · ${summary.critical_count} critical`;
  $("#metric-observation-context").textContent = summary.data_mode === "synthetic-demo" ? "Synthetic examples" : "Selected view";
  $("#alert-count").textContent = String(summary.active_alert_count); renderCommodityChart(summary.commodity_risk); renderPriorityList(summary.top_alerts);
}

function renderCommodityChart(items) {
  const root = $("#commodity-chart"); root.replaceChildren();
  if (!items.length) { root.append(textElement("p", "empty-state", "No observations match these filters.")); return; }
  items.forEach((item) => {
    const row = textElement("div", "chart-row", ""); row.append(textElement("span", "chart-label", item.commodity));
    const track = textElement("div", "chart-track", ""); const level = item.average_risk >= 70 ? "critical" : item.average_risk >= 50 ? "high" : item.average_risk >= 30 ? "moderate" : "low";
    const fill = document.createElement("progress"); fill.className = `chart-progress ${level}`; fill.max = 100; fill.value = Math.max(0, Math.min(100, item.average_risk)); fill.setAttribute("aria-label", `${item.commodity} average risk ${item.average_risk.toFixed(1)} out of 100`); track.append(fill);
    row.append(track, textElement("strong", "chart-value", item.average_risk.toFixed(1))); root.append(row);
  });
}

function renderPriorityList(items) {
  const root = $("#priority-list"); root.replaceChildren();
  if (!items.length) { root.append(textElement("p", "empty-state", "No active watch signals in this view.")); return; }
  items.slice(0, 4).forEach((item) => {
    const row = textElement("div", "priority-item", ""); row.append(textElement("span", `priority-marker ${riskClass(item.risk_level)}`, ""));
    const details = textElement("div", "priority-details", ""); details.append(textElement("div", "priority-name", `${item.commodity} · ${item.market}`));
    details.append(textElement("div", "priority-sub", `${item.region} · ${formatDate(item.observed_at)}`));
    const score = textElement("div", "priority-score", item.risk_score.toFixed(1)); score.append(textElement("span", "priority-level", item.risk_level)); row.append(details, score); root.append(row);
  });
}


function renderTrends(items, total) {
  const root = $("#history-chart"); root.replaceChildren();
  $("#history-count").textContent = `${total} observations`;
  if (!items.length) {
    root.append(textElement("p", "empty-state", "No observations were recorded in the selected 30-day window."));
    return;
  }
  items.forEach((item) => {
    const row = textElement("div", "history-row", "");
    row.append(textElement("span", "history-date", new Intl.DateTimeFormat(undefined, { day: "2-digit", month: "short" }).format(new Date(`${item.period}T00:00:00Z`))));
    const track = textElement("div", "history-track", "");
    const level = item.average_risk >= 70 ? "critical" : item.average_risk >= 50 ? "high" : item.average_risk >= 30 ? "moderate" : "low";
    const progress = document.createElement("progress"); progress.className = `history-progress ${level}`; progress.max = 100; progress.value = item.average_risk;
    progress.setAttribute("aria-label", `${item.period}: average risk ${item.average_risk} out of 100`); track.append(progress);
    row.append(track, textElement("strong", "history-value", item.average_risk.toFixed(1)));
    row.append(textElement("span", "history-sample", `${item.observation_count} obs`)); root.append(row);
  });
}

function renderAnomalies(result) {
  const root = $("#anomaly-list"); root.replaceChildren();
  $("#anomaly-count").textContent = String(result.anomaly_count);
  $("#anomaly-coverage").textContent = `${result.eligible_series_count} eligible · ${result.insufficient_history_count} need more history`;
  if (!result.items.length) {
    const message = result.eligible_series_count === 0
      ? "Repeated history is still required. Each market and commodity series needs at least five earlier observations."
      : "No adverse statistical deviations met the current review thresholds.";
    root.append(textElement("p", "empty-state", message)); return;
  }
  result.items.slice(0, 5).forEach((item) => {
    const row = textElement("div", "anomaly-item", "");
    const marker = textElement("span", "anomaly-marker", "!");
    const detail = textElement("div", "anomaly-detail", "");
    detail.append(textElement("strong", "anomaly-title", `${item.metric_label} · ${item.commodity}`));
    detail.append(textElement("span", "anomaly-sub", `${item.market} · ${item.region} · ${item.source_type === "synthetic" ? "Synthetic demo" : "Operator"}`));
    detail.append(textElement("span", "anomaly-sub", `Baseline ${item.baseline_median} → latest ${item.current_value}`));
    const statistic = item.modified_z_score === null ? "Stable baseline break" : `MAD z ${item.modified_z_score.toFixed(2)}`;
    row.append(marker, detail, textElement("span", "anomaly-stat", statistic)); root.append(row);
  });
}

function populateScenarioOptions(items) {
  const select = $("#scenario-observation"); const selected = select.value;
  select.replaceChildren(new Option("Choose an observation", ""));
  items.forEach((item) => {
    const label = `${item.commodity} · ${item.market} · ${item.region} · ${item.risk_score.toFixed(1)} risk`;
    select.add(new Option(label, String(item.id)));
  });
  if (items.some((item) => String(item.id) === selected)) select.value = selected;
}

async function submitScenario(event) {
  event.preventDefault();
  const form = event.currentTarget;
  if (!form.reportValidity()) return;
  const selectedId = $("#scenario-observation").value;
  const baseline = state.observations.find((item) => String(item.id) === selectedId);
  if (!baseline) { showToast("Choose an observation to use as the scenario baseline.", true); return; }
  const button = $("#run-scenario"); const resultRoot = $("#scenario-result");
  button.disabled = true; resultRoot.replaceChildren(textElement("p", "empty-state", "Calculating scenario…"));
  const data = new FormData(form);
  const payload = {
    baseline: {
      region: baseline.region, market: baseline.market, commodity: baseline.commodity,
      observed_at: baseline.observed_at, stock_days: Number(baseline.stock_days),
      price_change_pct: Number(baseline.price_change_pct), lead_time_days: Number(baseline.lead_time_days),
      supply_coverage_pct: Number(baseline.supply_coverage_pct), demand_pressure_pct: Number(baseline.demand_pressure_pct),
      source_name: baseline.source_name || "Operator submitted",
    },
    adjustments: {
      stock_days_delta: Number(data.get("stock_days_delta")),
      price_change_delta_pct: Number(data.get("price_change_delta_pct")),
      lead_time_delta_days: Number(data.get("lead_time_delta_days")),
      supply_coverage_delta_pct: Number(data.get("supply_coverage_delta_pct")),
      demand_pressure_delta_pct: Number(data.get("demand_pressure_delta_pct")),
    },
  };
  try {
    const result = await request("/scenarios/assess", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    resultRoot.replaceChildren();
    const headline = textElement("div", "scenario-headline", "");
    headline.append(textElement("div", "scenario-score", `${result.baseline.risk_score.toFixed(1)} → ${result.scenario.risk_score.toFixed(1)}`));
    const delta = result.risk_score_change > 0 ? `+${result.risk_score_change.toFixed(1)} risk points` : `${result.risk_score_change.toFixed(1)} risk points`;
    headline.append(textElement("span", result.risk_score_change > 0 ? "scenario-delta adverse" : "scenario-delta", delta));
    headline.append(textElement("span", `risk-pill ${riskClass(result.scenario.risk_level)}`, result.scenario.risk_level));
    resultRoot.append(headline);
    const changeList = textElement("div", "scenario-changes", "");
    Object.entries(result.component_contribution_changes).forEach(([key, value]) => {
      const row = textElement("div", "scenario-change", "");
      row.append(textElement("span", "", key.replaceAll("_", " ")));
      row.append(textElement("strong", value > 0 ? "adverse-change" : "favourable-change", `${value > 0 ? "+" : ""}${value.toFixed(1)}`));
      changeList.append(row);
    });
    resultRoot.append(changeList);
    if (result.clipped_fields.length) resultRoot.append(textElement("p", "scenario-clipped", `Input bounds applied to: ${result.clipped_fields.join(", ")}.`));
    resultRoot.append(textElement("p", "scenario-interpretation", "No observation was saved or changed. Review the assumptions before interpreting the result."));
  } catch (error) {
    resultRoot.replaceChildren(textElement("p", "form-message-error", error.message));
    showToast(error.message, true);
  } finally { button.disabled = false; }
}

function renderObservations(items, total, offset, limit) {
  const body = $("#observations-body"); body.replaceChildren();
  $("#table-count").textContent = total.toLocaleString() + " matching record" + (total === 1 ? "" : "s");
  const first = total ? offset + 1 : 0;
  const last = Math.min(offset + items.length, total);
  $("#table-page-label").textContent = "Showing " + first.toLocaleString() + "–" + last.toLocaleString() + " of " + total.toLocaleString();
  $("#previous-page").disabled = offset <= 0;
  $("#next-page").disabled = offset + items.length >= total;
  if (!items.length) { const tr = document.createElement("tr"); const td = textElement("td", "table-empty", "No observations match the selected filters."); td.colSpan = 7; tr.append(td); body.append(tr); return; }
  items.forEach((item) => {
    const tr = document.createElement("tr"); const commodity = document.createElement("td"); commodity.append(textElement("div", "td-primary", item.commodity));
    commodity.append(textElement("div", "td-secondary", item.market + " · " + formatDate(item.observed_at)));
    tr.append(commodity, textElement("td", "", item.region), textElement("td", "", Number(item.stock_days).toFixed(1) + " days"));
    tr.append(textElement("td", "", (Number(item.price_change_pct) > 0 ? "+" : "") + Number(item.price_change_pct).toFixed(1) + "%"));
    tr.append(textElement("td", "", Number(item.supply_coverage_pct).toFixed(1) + "%"));
    const scoreCell = document.createElement("td"); scoreCell.append(textElement("span", "risk-score-cell", item.risk_score.toFixed(1)), document.createTextNode(" "));
    scoreCell.append(textElement("span", "risk-pill " + riskClass(item.risk_level), item.risk_level)); tr.append(scoreCell);
    const sourceCell = document.createElement("td"); sourceCell.append(textElement("span", "source-pill " + (item.source_type === "synthetic" ? "synthetic" : "operator"), item.source_type === "synthetic" ? "Synthetic demo" : "Operator"));
    tr.append(sourceCell); body.append(tr);
  });
}

function populateSelect(select, values, label) {
  const current = select.value; select.replaceChildren(new Option(label, "")); values.forEach((value) => select.add(new Option(value, value)));
  if (values.includes(current)) select.value = current;
}

async function refreshDashboard() {
  const button = $("#refresh-button"); button.disabled = true;
  try {
    const health = await request("/health"); updateStatus(health);
    const query = new URLSearchParams();
    if ($("#region-filter").value) query.set("region", $("#region-filter").value);
    if ($("#commodity-filter").value) query.set("commodity", $("#commodity-filter").value);
    const searchTerm = $("#observation-search").value.trim();
    if (searchTerm) query.set("q", searchTerm);
    const suffix = query.toString() ? "?" + query.toString() : "";
    const filterSuffix = query.toString() ? "&" + query.toString() : "";
    const observationsQuery = new URLSearchParams(query);
    observationsQuery.set("limit", String(state.pageSize));
    observationsQuery.set("offset", String(state.observationOffset));
    const [summary, observations, options, trends, anomalies] = await Promise.all([
      request("/summary" + suffix),
      request("/observations?" + observationsQuery.toString()),
      request("/options"),
      request("/analytics/trends?days=30&bucket=day" + filterSuffix),
      request("/analytics/anomalies?" + query.toString())
    ]);
    state.summary = summary; state.observations = observations.items; state.observationTotal = observations.total_count;
    populateSelect($("#region-filter"), options.regions, "All regions"); populateSelect($("#commodity-filter"), options.commodities, "All commodities");
    renderSummary(summary); renderObservations(observations.items, observations.total_count, observations.offset, observations.limit);
    state.trends = trends.items; renderTrends(trends.items, trends.observation_count); renderAnomalies(anomalies); populateScenarioOptions(observations.items);
    $("#last-updated").textContent = `Updated ${new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(new Date())}`;
  } catch (error) {
    $("#connection-status").textContent = "Unavailable"; $(".status-dot").classList.add("offline"); $("#workspace-indicator").classList.add("offline"); showToast(error.message || "Unable to reach the FAREN API.", true);
  } finally { button.disabled = false; }
}

function exportCsv() {
  if (!state.observations.length) { showToast("There are no observations to export.", true); return; }
  const columns = ["id", "observed_at", "region", "market", "commodity", "stock_days", "price_change_pct", "lead_time_days", "supply_coverage_pct", "demand_pressure_pct", "risk_score", "risk_level", "source_name", "source_type"];
  const textColumns = new Set(["region", "market", "commodity", "source_name", "source_type", "risk_level"]);
  const escape = (value, key) => { let cell = String(value ?? ""); if (textColumns.has(key) && /^[\t\r\n ]*[=+@]/.test(cell)) cell = "'" + cell; if (textColumns.has(key) && /^[\t\r\n ]*-[^0-9.]/.test(cell)) cell = "'" + cell; return `"${cell.replaceAll('"', '""')}"`; };
  const lines = [columns.join(","), ...state.observations.map((row) => columns.map((key) => escape(row[key], key)).join(","))];
  const blob = new Blob([`\uFEFF${lines.join("\r\n")}`], { type: "text/csv;charset=utf-8" }); const url = URL.createObjectURL(blob); const anchor = document.createElement("a");
  anchor.href = url; anchor.download = `faren-observations-${new Date().toISOString().slice(0, 10)}.csv`; document.body.append(anchor); anchor.click(); anchor.remove(); URL.revokeObjectURL(url); showToast("CSV export prepared.");
}

async function submitObservation(event) {
  event.preventDefault(); const form = event.currentTarget; if (!form.reportValidity()) return;
  const button = $("#submit-observation"); const message = $("#form-message"); button.disabled = true; message.textContent = "Saving observation…"; message.className = "";
  const formData = new FormData(form); const payload = {
    region: formData.get("region"), market: formData.get("market"), commodity: formData.get("commodity"), observed_at: new Date(formData.get("observed_at")).toISOString(),
    stock_days: Number(formData.get("stock_days")), price_change_pct: Number(formData.get("price_change_pct")), lead_time_days: Number(formData.get("lead_time_days")),
    supply_coverage_pct: Number(formData.get("supply_coverage_pct")), demand_pressure_pct: Number(formData.get("demand_pressure_pct")), source_name: formData.get("source_name"),
  };
  try {
    const saved = await request("/observations", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    message.textContent = `Saved · ${saved.risk_level} risk (${saved.risk_score}/100).`; message.className = "form-message-success"; showToast(`Observation saved with ${saved.risk_level.toLowerCase()} risk.`);
    form.reset(); form.elements.source_name.value = "Operator submitted"; form.elements.observed_at.value = localDateTimeValue(); await refreshDashboard();
  } catch (error) { message.textContent = error.message; message.className = "form-message-error"; showToast(error.message, true); }
  finally { button.disabled = false; }
}

function localDateTimeValue(date = new Date()) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function initialiseForm() { $("#observation-form").elements.observed_at.value = localDateTimeValue(); }
$("#refresh-button").addEventListener("click", refreshDashboard);
$("#region-filter").addEventListener("change", () => { state.observationOffset = 0; refreshDashboard(); });
$("#commodity-filter").addEventListener("change", () => { state.observationOffset = 0; refreshDashboard(); });
$("#observation-search").addEventListener("input", () => {
  window.clearTimeout(state.searchTimer); state.observationOffset = 0;
  state.searchTimer = window.setTimeout(refreshDashboard, 250);
});
$("#previous-page").addEventListener("click", () => { state.observationOffset = Math.max(0, state.observationOffset - state.pageSize); refreshDashboard(); });
$("#next-page").addEventListener("click", () => {
  if (state.observationOffset + state.pageSize < state.observationTotal) {
    state.observationOffset += state.pageSize; refreshDashboard();
  }
});
$("#export-button").addEventListener("click", exportCsv);
$("#observation-form").addEventListener("submit", submitObservation);
$("#scenario-form").addEventListener("submit", submitScenario); initialiseForm(); refreshDashboard();
