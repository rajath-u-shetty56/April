import assert from "node:assert/strict";
import test from "node:test";

import { calculateAdoption, calculateDepth } from "../lib/metrics.mjs";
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
  assert.equal(metric.exclusions.missing_account_context, 1);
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
