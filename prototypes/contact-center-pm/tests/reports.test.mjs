import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { createAnalyticsContext, runFeatureLandscape, runReport } from "../lib/reports.mjs";

const readJson = (name) => JSON.parse(readFileSync(new URL(`../data/${name}`, import.meta.url)));
const dataset = readJson("mock-data.json");
const definitions = readJson("analytics-definitions.json");

test("analytics context resolves unique definitions and displayed features", () => {
  const context = createAnalyticsContext(dataset, definitions);
  assert.equal(context.features.size, 6);
  assert.equal(context.behaviors.get("call_started").supporting, true);
  assert.throws(() => createAnalyticsContext(dataset, { ...definitions, features: [...definitions.features, definitions.features[0]] }), /Duplicate feature key/);
  assert.throws(() => createAnalyticsContext(dataset, { ...definitions, features: [{ key: "bad", behavior: "missing" }] }), /Missing behavior/);
  assert.throws(() => createAnalyticsContext(dataset, { ...definitions, reports: [{ key: "bad", type: "adoption", audience: "missing" }] }), /Missing audience/);
  assert.throws(() => createAnalyticsContext(dataset, { ...definitions, reports: [{ key: "bad", type: "magic", audience: "active_contact_center_accounts" }] }), /Unsupported report type/);
  assert.throws(() => createAnalyticsContext(dataset, { ...definitions, features: [{ key: "bad", behavior: "call_started" }] }), /supporting behavior/);
});

test("reports expose a common explainable result shape", () => {
  const context = createAnalyticsContext(dataset, definitions);
  const adoption = runReport("feature_adoption", { feature: "supervisor_listen", end: "2026-10-01T00:00:00Z" }, context);
  assert.equal(adoption.formula, "adopting eligible accounts / eligible accounts × 100");
  assert.equal(adoption.audience.key, "active_contact_center_accounts");
  assert.equal(typeof adoption.population.numerator, "number");
  assert.ok(Array.isArray(adoption.evidence.adopting_accounts));
  assert.ok(adoption.warnings.every(({ code }) => typeof code === "string"));

  const depth = runReport("feature_depth", { feature: "supervisor_listen", end: "2026-10-01T00:00:00Z" }, context);
  assert.equal(depth.formula, "median qualifying events per adopting account");
  assert.equal("numerator" in depth.population, false);
  assert.ok(depth.evidence.counts_by_account);
});

test("landscape runs every lens for every displayed feature", () => {
  const context = createAnalyticsContext(dataset, definitions);
  const rows = runFeatureLandscape({ end: "2026-10-01T00:00:00Z" }, context);
  assert.equal(rows.length, 6);
  assert.deepEqual(Object.keys(rows[0]).sort(), ["abandonment", "adoption", "depth", "feature", "stickiness"]);
});

test("fixture results match independently declared acceptance values", () => {
  const context = createAnalyticsContext(dataset, definitions);
  const expected = readJson("expected-results.json");
  for (const [key, expectation] of Object.entries(expected.acceptance)) {
    const actual = runReport(expectation.report, { feature: expectation.feature, end: expected.as_of }, context);
    assert.equal(actual.value, expectation.value, key);
    assert.deepEqual(actual.evidence[expectation.membership_field], expectation.accounts, key);
  }
  const listen = runReport("feature_adoption", { feature: "supervisor_listen", end: expected.as_of }, context);
  assert.equal(listen.exclusions.missing_account_context, 1);
  assert.ok(listen.warnings.some(({ code }) => code === "incomplete_coverage"));
  const callback = runReport("feature_abandonment", { feature: "callback", end: expected.as_of }, context);
  assert.deepEqual(callback.evidence.lost_eligibility, ["kilo"]);
  assert.equal(callback.evidence.current_period.end, expected.as_of);
});
