import assert from "node:assert/strict";
import test from "node:test";

import { calculateAbandonment, calculateAdoption, calculateDepth, calculateStickiness } from "../lib/metrics.mjs";
import { buildGroupTimeline } from "../lib/state.mjs";

const profile = (key, status = "active") => ({ event: "$groupidentify", timestamp: "2026-01-01T00:00:00Z", properties: { $group_type: "account", $group_key: key, $group_set: { status } } });
const use = (key, minute, extra = {}) => ({ event: "listen_started", timestamp: `2026-02-01T00:${String(minute).padStart(2, "0")}:00Z`, groups: key ? { account: key } : {}, properties: { product: "contact_center", ...extra } });
const events = [profile("acme"), profile("bravo"), profile("charlie", "cancelled"), use("acme", 1), use("acme", 2), use("bravo", 3), use(null, 4)];
const input = {
  events,
  accounts: [{ key: "acme" }, { key: "bravo" }, { key: "charlie" }],
  interval: { start: "2026-02-01T00:00:00Z", end: "2026-03-01T00:00:00Z" },
  behavior: { key: "listen", condition: { path: "event", operator: "equals", value: "listen_started" } },
  audience: { key: "active", condition: { path: "group.status", operator: "equals", value: "active" } },
  timeline: buildGroupTimeline(events, "account"),
  coverage: [{ product: "contact_center", start: "2026-02-01T00:00:00Z", end: "2026-02-20T00:00:00Z", state: "complete" }],
  product: "contact_center",
};

test("adoption uses period-end audience and exposes exact evidence", () => {
  const metric = calculateAdoption(input);
  assert.equal(metric.value, 100);
  assert.deepEqual(metric.population, { numerator: 2, denominator: 2 });
  assert.deepEqual(metric.evidence.adopting_accounts, ["acme", "bravo"]);
  assert.deepEqual(metric.evidence.eligible_accounts, ["acme", "bravo"]);
  assert.equal(metric.exclusions.missing_account, 1);
  assert.ok(metric.warnings.some(({ code }) => code === "incomplete_coverage"));
});

test("depth is median usage per adopting account and keeps outliers in evidence", () => {
  const outlierEvents = [...events, ...Array.from({ length: 20 }, (_, index) => use("acme", 10 + index))];
  const metric = calculateDepth({ ...input, events: outlierEvents });
  assert.equal(metric.value, 11.5);
  assert.equal(metric.population.adopting_accounts, 2);
  assert.deepEqual(metric.evidence.counts_by_account, { acme: 22, bravo: 1 });
  assert.equal(metric.evidence.maximum.account, "acme");
});

test("depth calculates an even-sized median", () => {
  const metric = calculateDepth(input);
  assert.equal(metric.value, 1.5);
});

test("stickiness uses complete ISO weeks and configured active-week threshold", () => {
  const weekly = ["2026-08-24", "2026-08-31", "2026-09-07", "2026-09-14", "2026-09-21"];
  const stickyEvents = [profile("acme"), profile("bravo"), profile("inactive-current")];
  weekly.forEach((date, week) => {
    stickyEvents.push({ ...use("acme", 1), timestamp: `${date}T10:00:00Z` });
    if (week >= 2) stickyEvents.push({ ...use("bravo", 2), timestamp: `${date}T10:00:00Z` });
  });
  // Exact current-week end belongs to the following, excluded week.
  stickyEvents.push({ ...use("bravo", 3), timestamp: "2026-09-28T00:00:00Z" });
  const metric = calculateStickiness({
    ...input,
    events: stickyEvents,
    accounts: [{ key: "acme" }, { key: "bravo" }, { key: "inactive-current" }],
    timeline: buildGroupTimeline(stickyEvents, "account"),
    interval: { start: "2026-09-21T00:00:00Z", end: "2026-09-28T00:00:00Z" },
    lookback_weeks: 4,
    minimum_active_weeks: 3,
  });
  assert.deepEqual(metric.evidence.sticky_accounts, ["acme"]);
  assert.equal(metric.value, 50);
  assert.deepEqual(metric.evidence.current_active_accounts, ["acme", "bravo"]);
  assert.deepEqual(metric.population, { numerator: 1, denominator: 2 });
  assert.equal(metric.evidence.activity_by_account.bravo.lookback_active_weeks, 2);
  assert.ok(metric.warnings.some(({ code }) => code === "incomplete_coverage"));
});

test("metrics reject same-named events from another product", () => {
  const metric = calculateAdoption({
    ...input,
    events: [...events, { ...use("charlie", 8), properties: { product: "another_product" } }],
    audience: { key: "all", condition: { path: "group.status", operator: "in", value: ["active", "cancelled"] } },
  });
  assert.equal(metric.evidence.adopting_accounts.includes("charlie"), false);
  assert.equal(metric.exclusions.wrong_product, 1);
});

test("abandonment compares equal windows and separates lost eligibility", () => {
  const history = [
    profile("acme"), profile("bravo"), profile("charlie"),
    { event: "$groupidentify", timestamp: "2026-02-15T00:00:00Z", properties: { $group_type: "account", $group_key: "charlie", $group_set: { status: "cancelled" } } },
    { ...use("acme", 1), timestamp: "2026-01-15T00:00:00Z" },
    { ...use("bravo", 2), timestamp: "2026-01-16T00:00:00Z" },
    { ...use("bravo", 3), timestamp: "2026-02-16T00:00:00Z" },
    { ...use("charlie", 4), timestamp: "2026-01-17T00:00:00Z" },
  ];
  const metric = calculateAbandonment({
    ...input,
    events: history,
    timeline: buildGroupTimeline(history, "account"),
    interval: { start: "2026-02-01T00:00:00Z", end: "2026-03-01T00:00:00Z" },
  });
  assert.deepEqual(metric.evidence.abandoned_accounts, ["acme"]);
  assert.deepEqual(metric.evidence.lost_eligibility, ["charlie"]);
  assert.deepEqual(metric.evidence.previous_period, { start: "2026-01-04T00:00:00.000Z", end: "2026-02-01T00:00:00.000Z" });
  assert.equal(metric.value, 50);
  assert.equal(JSON.stringify(metric).includes("churn"), false);
});
