"use strict";

const API = "/api/v1";
const state = { observations: [], summary: null, toastTimer: null };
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
  const isDemo = health.data_mode === "synthetic-demo"; const isMixed = health.data_mode === "mixed";
  $("#connection-status").textContent = "Connected"; $(".status-dot").classList.remove("offline"); $("#workspace-indicator").classList.remove("offline");
  $("#data-mode-label").textContent = isDemo ? "Synthetic demo workspace" : isMixed ? "Mixed-source workspace" : "Operator data workspace";
  $("#data-mode-description").textContent = isDemo ? "Illustrative records only. No live market feed is connected." : isMixed ? "Synthetic and operator-submitted observations are present." : "Records are operator-submitted and not independently verified.";
  $("#api-version").textContent = `v${health.version}`; $("#workspace-count").textContent = health.observation_count.toLocaleString(); $("#footer-version").textContent = health.version;
}

function renderSummary(summary) {
  setMetric("#metric-observations", summary.observation_count.toLocaleString()); setMetric("#metric-average", summary.average_risk.toFixed(1));
  setMetric("#metric-active", summary.active_alert_count.toLocaleString()); setMetric("#metric-critical", summary.critical_count.toLocaleString());
  $("#average-track").value = Math.max(0, Math.min(100, summary.average_risk));
  $("#average-context").textContent = summary.average_risk >= 50 ? "Elevated pressure" : "Weighted index";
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

function renderObservations(items) {
  const body = $("#observations-body"); body.replaceChildren(); $("#table-count").textContent = `${items.length} record${items.length === 1 ? "" : "s"}`;
  $("#table-page-label").textContent = `Showing ${items.length} latest record${items.length === 1 ? "" : "s"}`;
  if (!items.length) { const tr = document.createElement("tr"); const td = textElement("td", "table-empty", "No observations match the selected filters."); td.colSpan = 7; tr.append(td); body.append(tr); return; }
  items.forEach((item) => {
    const tr = document.createElement("tr"); const commodity = document.createElement("td"); commodity.append(textElement("div", "td-primary", item.commodity));
    commodity.append(textElement("div", "td-secondary", `${item.market} · ${formatDate(item.observed_at)}`));
    tr.append(commodity, textElement("td", "", item.region), textElement("td", "", `${Number(item.stock_days).toFixed(1)} days`));
    tr.append(textElement("td", "", `${Number(item.price_change_pct) > 0 ? "+" : ""}${Number(item.price_change_pct).toFixed(1)}%`));
    tr.append(textElement("td", "", `${Number(item.supply_coverage_pct).toFixed(1)}%`));
    const scoreCell = document.createElement("td"); scoreCell.append(textElement("span", "risk-score-cell", item.risk_score.toFixed(1)), document.createTextNode(" "));
    scoreCell.append(textElement("span", `risk-pill ${riskClass(item.risk_level)}`, item.risk_level)); tr.append(scoreCell);
    const sourceCell = document.createElement("td"); sourceCell.append(textElement("span", `source-pill ${item.source_type === "synthetic" ? "synthetic" : "operator"}`, item.source_type === "synthetic" ? "Synthetic demo" : "Operator"));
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
    const query = new URLSearchParams(); if ($("#region-filter").value) query.set("region", $("#region-filter").value);
    if ($("#commodity-filter").value) query.set("commodity", $("#commodity-filter").value); const suffix = query.toString() ? `?${query.toString()}` : "";
    const [summary, observations, options] = await Promise.all([request(`/summary${suffix}`), request(`/observations?${query.toString()}${query.toString() ? "&" : ""}limit=100`), request("/options")]);
    state.summary = summary; state.observations = observations.items; populateSelect($("#region-filter"), options.regions, "All regions"); populateSelect($("#commodity-filter"), options.commodities, "All commodities");
    renderSummary(summary); renderObservations(observations.items);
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

function localDateTimeValue(date = new Date()) {\n  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);\n}\n\nfunction initialiseForm() { $("#observation-form").elements.observed_at.value = localDateTimeValue(); }
$("#refresh-button").addEventListener("click", refreshDashboard); $("#region-filter").addEventListener("change", refreshDashboard);
$("#commodity-filter").addEventListener("change", refreshDashboard); $("#export-button").addEventListener("click", exportCsv);
$("#observation-form").addEventListener("submit", submitObservation); initialiseForm(); refreshDashboard();
