import assert from "node:assert/strict";
import test from "node:test";

import { containsTimestamp, inclusiveDateEnd, latestCompleteIsoWeek, parseUtc, previousEqualInterval, previousIsoWeeks, rollingInterval } from "../lib/time.mjs";
import { buildGroupTimeline, coverageForInterval, groupStateAt } from "../lib/state.mjs";

test("intervals are half-open and rolling comparisons have equal length", () => {
  const interval = rollingInterval("2026-10-01T00:00:00Z", 30);
  assert.deepEqual(interval, { start: "2026-09-01T00:00:00.000Z", end: "2026-10-01T00:00:00.000Z" });
  assert.equal(containsTimestamp(interval, interval.start), true);
  assert.equal(containsTimestamp(interval, interval.end), false);
  assert.deepEqual(previousEqualInterval(interval), { start: "2026-08-02T00:00:00.000Z", end: interval.start });
});

test("complete ISO weeks exclude the current partial week", () => {
  const week = latestCompleteIsoWeek("2026-09-30T12:00:00Z");
  assert.deepEqual(week, { start: "2026-09-21T00:00:00.000Z", end: "2026-09-28T00:00:00.000Z" });
  assert.deepEqual(previousIsoWeeks(week, 2), [
    { start: "2026-09-14T00:00:00.000Z", end: "2026-09-21T00:00:00.000Z" },
    { start: "2026-09-07T00:00:00.000Z", end: "2026-09-14T00:00:00.000Z" },
  ]);
});

test("UI dates are inclusive and timestamp parsing rejects offsets and impossible dates", () => {
  assert.equal(inclusiveDateEnd("2026-09-30"), "2026-10-01T00:00:00.000Z");
  assert.throws(() => parseUtc("2026-02-30T00:00:00Z"), /Invalid UTC timestamp/);
  assert.throws(() => parseUtc("2026-09-30T05:30:00+05:30"), /Invalid UTC timestamp/);
});

test("historical group state merges only changes known before the endpoint", () => {
  const events = [
    { event: "$groupidentify", timestamp: "2026-01-01T00:00:00Z", properties: { $group_type: "account", $group_key: "acme", $group_set: { plan: "basic", status: "active" } } },
    { event: "$groupidentify", timestamp: "2026-02-01T00:00:00Z", properties: { $group_type: "account", $group_key: "acme", $group_set: { plan: "growth" } } },
  ];
  const timeline = buildGroupTimeline(events, "account");
  assert.deepEqual(groupStateAt(timeline, "acme", "2026-02-01T00:00:00Z"), { plan: "basic", status: "active" });
  assert.deepEqual(groupStateAt(timeline, "acme", "2026-02-01T00:00:01Z"), { plan: "growth", status: "active" });
});

test("coverage reports complete, partial, and missing ranges", () => {
  const coverage = [
    { product: "contact_center", start: "2026-01-01T00:00:00Z", end: "2026-01-20T00:00:00Z", state: "complete" },
    { product: "contact_center", start: "2026-01-20T00:00:00Z", end: "2026-02-01T00:00:00Z", state: "partial" },
  ];
  assert.equal(coverageForInterval(coverage, "contact_center", { start: "2026-01-05T00:00:00Z", end: "2026-01-10T00:00:00Z" }).state, "complete");
  assert.equal(coverageForInterval(coverage, "contact_center", { start: "2026-01-15T00:00:00Z", end: "2026-01-25T00:00:00Z" }).state, "partial");
  const missing = coverageForInterval(coverage, "contact_center", { start: "2025-12-01T00:00:00Z", end: "2025-12-10T00:00:00Z" });
  assert.equal(missing.state, "missing");
  assert.ok(missing.uncovered.length > 0);
});
