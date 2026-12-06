import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";

import { generateDataset } from "../data/generate-mock-data.mjs";
import { createAnalyticsContext, runReport } from "../lib/reports.mjs";

const requiredScenarios = [
  "outlier_depth",
  "abandonment",
  "entitled_without_usage",
  "historical_usage_without_current_entitlement",
  "missing_account_context",
  "event_version_evolution",
  "incomplete_coverage",
  "boundary_time",
];

test("fixture generation is deterministic and covers at least 90 days", () => {
  const first = generateDataset();
  const second = generateDataset();
  assert.deepEqual(first, second);
  assert.ok(Date.parse(first.metadata.period_end) - Date.parse(first.metadata.period_start) >= 90 * 86_400_000);
});

test("fixture contains realistic account, group history, and behavior coverage", () => {
  const dataset = generateDataset();
  assert.ok(dataset.accounts.length >= 10 && dataset.accounts.length <= 15);
  assert.equal(new Set(dataset.accounts.map(({ key }) => key)).size, dataset.accounts.length);
  assert.ok(dataset.events.some(({ event }) => event === "$groupidentify"));

  const eventNames = new Set(dataset.events.map(({ event }) => event));
  for (const name of [
    "call_initiated",
    "call_connected",
    "call_transfer_initiated",
    "call_transfer_completed",
    "callback_requested",
    "callback_fulfilled",
    "listen_started",
    "whisper_started",
    "barge_started",
    "call_summary_generated",
  ]) {
    assert.ok(eventNames.has(name), `missing ${name}`);
  }
});

test("fixture names every required stress scenario", () => {
  const scenarios = new Set(generateDataset().metadata.scenarios.map(({ key }) => key));
  for (const key of requiredScenarios) assert.ok(scenarios.has(key), `missing ${key}`);
});

test("fixture includes account history, event evolution, missing context, and incomplete coverage", () => {
  const dataset = generateDataset();
  const histories = dataset.events.filter(({ event }) => event === "$groupidentify");
  const historyCounts = Object.groupBy(histories, ({ properties }) => properties.$group_key);
  assert.ok(Object.values(historyCounts).some((changes) => changes.length > 1));

  const ticketVersions = new Set(
    dataset.events.filter(({ event }) => event === "call_summary_generated").map(({ properties }) => properties.version),
  );
  assert.deepEqual([...ticketVersions].sort(), [1, 2]);
  assert.ok(dataset.events.some(({ event, groups }) => event !== "$groupidentify" && !groups?.account));
  assert.ok(dataset.coverage.some(({ state }) => state === "partial"));
});

test("stress scenarios remain explainable through semantic reports", () => {
  const dataset = generateDataset();
  const definitions = JSON.parse(readFileSync(new URL("../data/analytics-definitions.json", import.meta.url)));
  const context = createAnalyticsContext(dataset, definitions);
  const filters = { feature: "supervisor_listen", end: dataset.metadata.period_end };
  const adoption = runReport("feature_adoption", filters, context);
  const depth = runReport("feature_depth", { ...filters, feature: "call_transfer" }, context);
  const nonAdopters = adoption.evidence.eligible_accounts.filter((account) => !adoption.evidence.adopting_accounts.includes(account));

  assert.ok(nonAdopters.length > 0, "unplanned PM question: which eligible accounts did not adopt?");
  assert.equal(adoption.exclusions.missing_account, 1);
  assert.ok(adoption.warnings.some(({ code }) => code === "incomplete_coverage"));
  assert.equal(depth.evidence.maximum.account, "golf");
  assert.ok(depth.evidence.maximum.count > depth.value);
  const startBoundary = dataset.events.find(({ properties }) => properties.boundary === "start");
  const endBoundary = dataset.events.find(({ properties }) => properties.boundary === "end");
  assert.ok(adoption.evidence.observed_event_count > 0);
  assert.equal(startBoundary.timestamp, adoption.period.start);
  assert.equal(endBoundary.timestamp, adoption.period.end);
});
