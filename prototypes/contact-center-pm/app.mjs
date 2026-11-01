import { createAnalyticsContext, runFeatureLandscape } from "./lib/reports.mjs";
import { inclusiveDateEnd } from "./lib/time.mjs";

const $ = (selector) => document.querySelector(selector);
const formatPercent = (value) => value === null ? "Unavailable" : `${value.toFixed(1)}%`;
const formatNumber = (value) => value === null ? "Unavailable" : Number.isInteger(value) ? String(value) : value.toFixed(1);
const formatDate = (value) => new Intl.DateTimeFormat("en", { month: "short", day: "numeric", timeZone: "UTC" }).format(new Date(value));
let context;
let currentRows = [];

async function load() {
  const [datasetResponse, definitionsResponse] = await Promise.all([fetch("./data/mock-data.json"), fetch("./data/analytics-definitions.json")]);
  if (!datasetResponse.ok || !definitionsResponse.ok) throw new Error("The prototype JSON files could not be loaded.");
  const [dataset, definitions] = await Promise.all([datasetResponse.json(), definitionsResponse.json()]);
  context = createAnalyticsContext(dataset, definitions);
  populateFilters(dataset, definitions);
  render();
}

function populateFilters(dataset, definitions) {
  const plans = [...new Set(dataset.accounts.map(({ plan }) => plan))].sort();
  const segments = [...new Set(dataset.accounts.map(({ segment }) => segment))].sort();
  for (const value of plans) $("#plan-filter").add(new Option(value[0].toUpperCase() + value.slice(1), value));
  for (const value of segments) $("#segment-filter").add(new Option(value, value));
  for (const value of definitions.supported_windows) $("#window-filter").add(new Option(`Last ${value} days`, String(value)));
  for (const audience of definitions.audiences) $("#audience-filter").add(new Option(audience.label, audience.key));
  $("#audience-filter").value = "active_contact_center_accounts";
  for (const feature of definitions.features) $("#feature-filter").add(new Option(feature.label, feature.key));
}

function filters() {
  return {
    end: inclusiveDateEnd($("#end-date").value),
    window_days: Number($("#window-filter").value),
    audience: $("#audience-filter").value,
    plan: $("#plan-filter").value,
    segment: $("#segment-filter").value,
  };
}

function render() {
  try {
    const allRows = runFeatureLandscape(filters(), context);
    const featureFilter = $("#feature-filter").value;
    currentRows = featureFilter === "all" ? allRows : allRows.filter(({ feature }) => feature.key === featureFilter);
    renderQuality(currentRows);
    renderCards(currentRows);
    renderMatrix(currentRows);
    renderBars("#stickiness-chart", currentRows, "stickiness");
    renderBars("#abandonment-chart", currentRows, "abandonment");
  } catch (error) {
    renderFailure(error.message);
  }
}

function renderQuality(rows) {
  const warnings = [...new Map(rows.flatMap((row) => Object.values(row).filter((value) => value?.warnings).flatMap(({ warnings }) => warnings)).map((warning) => [warning.code, warning])).values()];
  const exclusionCount = rows.flatMap((row) => Object.values(row).filter((value) => value?.exclusions)).reduce((total, metric) => total + Object.values(metric.exclusions).reduce((sum, count) => sum + count, 0), 0);
  const element = $("#quality-summary");
  element.classList.toggle("warning", warnings.length > 0 || exclusionCount > 0);
  const details = [warnings.map(({ message, code }) => message ?? code).join(" "), exclusionCount ? `${exclusionCount} metric-level exclusions are documented in evidence; one record may affect more than one metric.` : ""].filter(Boolean).join(" ");
  element.innerHTML = `<span class="quality-dot"></span><p><strong>${warnings.length || exclusionCount ? "Use with context" : "Coverage complete"}.</strong> ${details || "The selected period has complete instrumentation coverage and no qualifying records were excluded."}</p>`;
}

function renderCards(rows) {
  $("#metric-cards").innerHTML = rows.map(({ feature, adoption, depth }) => `
    <article class="metric-card" data-testid="feature-card-${feature.key}">
      <header><div><h3>${escapeHtml(feature.label)}</h3><div class="period">${formatDate(adoption.period.start)}–${formatDate(adoption.period.end)}</div></div></header>
      <div class="metric-pair">
        <div><div class="metric-value">${formatPercent(adoption.value)}</div><div class="metric-label">eligible accounts adopted</div></div>
        <div><div class="metric-value">${formatNumber(depth.value)}</div><div class="metric-label">median uses / adopter</div></div>
      </div>
      <div class="meter" aria-hidden="true"><span style="width:${Math.max(0, Math.min(100, adoption.value ?? 0))}%"></span></div>
      <button class="evidence-button" data-feature="${feature.key}" data-lens="adoption">View evidence →</button>
    </article>`).join("");
  $("#metric-cards").querySelectorAll("button").forEach((button) => button.addEventListener("click", () => openEvidence(button.dataset.feature, button.dataset.lens)));
}

function median(values) {
  const sorted = values.filter((value) => value !== null).sort((a, b) => a - b);
  if (!sorted.length) return 0;
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

function renderMatrix(rows) {
  const adoptionThreshold = median(rows.map(({ adoption }) => adoption.value));
  const depthThreshold = median(rows.map(({ depth }) => depth.value));
  const maxDepth = Math.max(1, ...rows.map(({ depth }) => depth.value ?? 0));
  $("#matrix-thresholds").textContent = `Medians: ${adoptionThreshold.toFixed(1)}% adoption · ${depthThreshold.toFixed(1)} uses`;
  $("#feature-matrix").innerHTML = rows.map(({ feature, adoption, depth }) => {
    const left = Math.max(3, Math.min(96, adoption.value ?? 0));
    const bottom = Math.max(4, Math.min(94, ((depth.value ?? 0) / maxDepth) * 90));
    return `<button class="matrix-point" style="left:${left}%;bottom:${bottom}%" data-feature="${feature.key}" data-lens="depth" aria-label="${escapeHtml(feature.label)}: ${formatPercent(adoption.value)} adoption and ${formatNumber(depth.value)} median uses"><span>${escapeHtml(feature.label)}</span></button>`;
  }).join("");
  $("#feature-matrix").querySelectorAll("button").forEach((button) => button.addEventListener("click", () => openEvidence(button.dataset.feature, button.dataset.lens)));
}

function renderBars(selector, rows, lens) {
  $(selector).innerHTML = rows.map(({ feature, [lens]: metric }) => `
    <button class="bar-row ${lens}" data-feature="${feature.key}" data-lens="${lens}" aria-label="View ${feature.label} ${lens} evidence">
      <span>${escapeHtml(feature.label)}</span><span class="bar-track"><span class="bar-fill" style="width:${Math.max(0, Math.min(100, metric.value ?? 0))}%"></span></span><strong>${metric.value === null ? "—" : `${metric.value.toFixed(0)}%`}</strong>
    </button>`).join("");
  $(selector).querySelectorAll("button").forEach((button) => button.addEventListener("click", () => openEvidence(button.dataset.feature, button.dataset.lens)));
}

function openEvidence(featureKey, lens) {
  const row = currentRows.find(({ feature }) => feature.key === featureKey);
  const metric = row[lens];
  $("#evidence-title").textContent = `${row.feature.label} · ${metric.report.label}`;
  $("#evidence-content").innerHTML = `
    <section class="evidence-block"><h3>Result</h3><p><strong>${escapeHtml(metric.question)}</strong></p><p class="metric-value">${lens === "depth" ? formatNumber(metric.value) : formatPercent(metric.value)}</p><p><strong>Formula:</strong> ${escapeHtml(metric.formula)}</p></section>
    <section class="evidence-block"><h3>Definitions</h3><p><strong>Behavior</strong></p><pre>${escapeHtml(JSON.stringify(metric.behavior, null, 2))}</pre><p><strong>Audience</strong></p><pre>${escapeHtml(JSON.stringify(metric.audience, null, 2))}</pre></section>
    <section class="evidence-block"><h3>Period and population</h3><p>${escapeHtml(metric.period.start)} → ${escapeHtml(metric.period.end)} (end excluded)</p><pre>${escapeHtml(JSON.stringify(metric.population, null, 2))}</pre></section>
    <section class="evidence-block"><h3>Contributing evidence</h3><pre>${escapeHtml(JSON.stringify(metric.evidence, null, 2))}</pre></section>
    <section class="evidence-block"><h3>Reliability</h3><pre>${escapeHtml(JSON.stringify({ coverage: metric.coverage, exclusions: metric.exclusions, warnings: metric.warnings }, null, 2))}</pre></section>`;
  $("#evidence-dialog").showModal();
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"]/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[character]);
}

function renderFailure(message) {
  const html = `<div class="error">${escapeHtml(message)}</div>`;
  $("#quality-summary").innerHTML = `<span class="quality-dot"></span><p><strong>Unable to calculate.</strong> ${escapeHtml(message)}</p>`;
  $("#metric-cards").innerHTML = html;
  $("#feature-matrix").innerHTML = html;
  $("#stickiness-chart").innerHTML = html;
  $("#abandonment-chart").innerHTML = html;
}

for (const id of ["#end-date", "#window-filter", "#audience-filter", "#plan-filter", "#segment-filter", "#feature-filter"]) $(id).addEventListener("change", render);
$("#reset-filters").addEventListener("click", () => { $("#end-date").value = "2026-09-30"; $("#window-filter").value = "30"; $("#audience-filter").value = "active_contact_center_accounts"; $("#plan-filter").value = "all"; $("#segment-filter").value = "all"; $("#feature-filter").value = "all"; render(); });
$("#close-evidence").addEventListener("click", () => $("#evidence-dialog").close());
load().catch((error) => renderFailure(error.message));
