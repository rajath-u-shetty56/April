import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const template = readFileSync(new URL(
  "../../src/analytics_platform/semantics/templates/semantics/dashboard_demo.html",
  import.meta.url,
), "utf8");
const script = template.match(/<script>([\s\S]*?)<\/script>/)[1];
const setup = script.split('    form.addEventListener("submit"')[0];

function dashboardContext() {
  const content = { innerHTML: "", textContent: "" };
  const config = { groupType: "enrollment" };
  const document = {
    getElementById: (key) =>
      key === "dashboard-config" ? { textContent: JSON.stringify(config) } : content,
  };
  return vm.createContext({ document, domContent: content });
}

test("overview uses configured data and never invents zeros for missing reports", () => {
  const context = dashboardContext();
  vm.runInContext(setup + `
    renderDashboard({
      period: {start: "2026-01-01T00:00:00Z", end: "2026-01-04T00:00:00Z"},
      sections: [{ title: "Activity", reports: [{
        report: {name: "Activation", key: "activation", type: "activation"},
        data: {activated_group_count: 1, eligible_group_count: 5, activation_rate: 20},
      }]}],
    });
  `, context);
  assert.doesNotMatch(context.domContent.innerHTML, /Active accounts|High-frequency accounts|\+0 versus/);
  assert.match(context.domContent.innerHTML, /1 of 5 eligible enrollments/);
});

test("trend keeps missing days visible and distinguishes a measured zero", () => {
  const context = dashboardContext();
  vm.runInContext(setup + `
    domContent.innerHTML = renderTrend({
      interval: "day",
      rows: [
        {period_start: "2026-01-01T00:00:00Z", value: 5},
        {period_start: "2026-01-03T00:00:00Z", value: 0},
      ],
    }, {start: "2026-01-01T00:00:00Z", end: "2026-01-04T00:00:00Z"});
  `, context);
  assert.match(context.domContent.innerHTML, /02 Jan 2026.*No bucket returned/s);
  assert.match(context.domContent.innerHTML, /03 Jan 2026.*<td>0<\/td>/s);
});

test("refresh preserves the current report and ignores an older response", async () => {
  const elements = new Map();
  const pending = [];
  const urls = [];
  const context = vm.createContext({
    document: {
      getElementById(key) {
        if (!elements.has(key)) elements.set(key, { setAttribute() {} });
        return elements.get(key);
      },
      querySelectorAll: () => [{
        value: "BBB-2014J",
        dataset: { profileProperty: "course" },
      }],
    },
    AbortController,
    URLSearchParams,
    location: { protocol: "http:" },
    history: { replaceState: (_state, _title, url) => urls.push(url) },
    fetch: (url, options) => new Promise((resolve) => pending.push({ url, options, resolve })),
  });
  const config = context.document.getElementById("dashboard-config");
  config.textContent = JSON.stringify({ apiUrl: "/results/", productKey: "example" });
  context.document.getElementById("content").innerHTML = "Previous dashboard";
  context.document.getElementById("start").value = "2026-01-01T00:00";
  context.document.getElementById("end").value = "2026-01-04T00:00";
  vm.runInContext(setup, context);

  const oldRequest = vm.runInContext("loadDashboard()", context);
  context.document.getElementById("end").value = "2026-01-05T00:00";
  const newRequest = vm.runInContext("loadDashboard()", context);
  assert.equal(elements.get("content").innerHTML, "Previous dashboard");
  assert.equal(pending[0].options.signal.aborted, true);
  const result = (title) => ({
    ok: true,
    json: async () => ({
      period: { start: "2026-01-01T00:00:00Z", end: "2026-01-05T00:00:00Z" },
      filters: { course: "BBB-2014J" },
      sections: [{ title, reports: [] }],
    }),
  });
  pending[1].resolve(result("Newest dashboard"));
  await newRequest;
  pending[0].resolve(result("Stale dashboard"));
  await oldRequest;
  assert.match(elements.get("content").innerHTML, /Newest dashboard/);
  assert.match(elements.get("report-context").innerHTML, /BBB-2014J/);
  assert.equal(urls.length, 1);
  const saved = new URLSearchParams(urls[0]);
  assert.equal(saved.get("end"), "2026-01-05T00:00:00.000Z");
  assert.deepEqual(JSON.parse(saved.get("profile_filters")), { course: "BBB-2014J" });

  context.document.getElementById("end").value = "";
  await vm.runInContext("loadDashboard()", context);
  assert.match(elements.get("content").innerHTML, /Newest dashboard/);
  assert.match(elements.get("load-status").textContent, /Enter a valid UTC start and end/);
  assert.equal(pending.length, 2);

  context.document.getElementById("end").value = "2026-01-06T00:00";
  const failed = vm.runInContext("loadDashboard()", context);
  pending[2].resolve({ ok: false, json: async () => ({ error: "Unsupported filter" }) });
  await failed;
  assert.match(elements.get("content").innerHTML, /Newest dashboard/);
  assert.match(elements.get("load-status").textContent, /Unsupported filter/);
  assert.equal(urls.length, 1);
});

test("retention names interval units and labels partial cohorts and denominators", () => {
  const context = dashboardContext();
  vm.runInContext(setup + `
    domContent.innerHTML = renderRetention({
      entity_kind: "group",
      interval: "week",
      cohort_mode: "first_seen",
      cohorts: {items: [{
        cohort_start: "2026-01-05T00:00:00Z",
        cohort_size: 5,
        periods: [{
          period_start: "2026-01-12T00:00:00Z", offset: 1,
          retained_entities: 2, retention_rate: 40,
        }],
      }]},
    }, {start: "2026-01-05T00:00:00Z", end: "2026-01-15T00:00:00Z"});
  `, context);
  assert.match(context.domContent.innerHTML, /Week 0/);
  assert.match(context.domContent.innerHTML, /2 \/ 5/);
  assert.match(context.domContent.innerHTML, /Partial/);
  assert.match(context.domContent.innerHTML, /5 enrollments/);
});

test("feature audit distinguishes empty eligibility from observed zero adoption", () => {
  const context = dashboardContext();
  vm.runInContext(setup + `
    domContent.innerHTML = renderFeatureAudit({ features: [{
      feature_name: "Forum", adoption_rate: 0,
      adopting_group_count: 0, eligible_group_count: 0, event_count: 0,
      popularity_rate: null, frequency_rate: null,
    }]});
  `, context);
  assert.match(context.domContent.innerHTML, /Unavailable/);
  assert.match(context.domContent.innerHTML, /Popularity: unavailable/);
  assert.match(context.domContent.innerHTML, /Active-day frequency: unavailable/);
  assert.doesNotMatch(context.domContent.innerHTML, />0%</);
});

test("weighted retention is not partial when only excluded cells are incomplete", () => {
  const context = dashboardContext();
  vm.runInContext(setup + `
    const cell = (start, complete) => ({
      period_start: start, offset: 0, retained_entities: 5, retention_rate: 100, complete,
    });
    domContent.innerHTML = renderRetention({
      entity_kind: "group",
      interval: "week",
      aggregate: [{offset: 0, cohort_size: 5, retained_entities: 5, retention_rate: 100}],
      cohorts: {items: [
        {cohort_start: "2026-01-05T00:00:00Z", cohort_size: 5,
          periods: [cell("2026-01-05T00:00:00Z", true)]},
        {cohort_start: "2026-01-12T00:00:00Z", cohort_size: 5,
          periods: [cell("2026-01-12T00:00:00Z", false)]},
      ]},
    }, {start: "2026-01-05T00:00:00Z", end: "2026-01-15T00:00:00Z"});
  `, context);
  const [, weighted, complete, incomplete] = context.domContent.innerHTML.split("<tr>").slice(1);
  assert.doesNotMatch(weighted, /Partial/);
  assert.doesNotMatch(complete, /Partial/);
  assert.match(incomplete, /Partial/);
});
