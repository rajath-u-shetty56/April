import assert from "node:assert/strict";
import test from "node:test";

import { evaluateCondition, matchesAudience, matchesBehavior } from "../lib/conditions.mjs";
import { buildGroupTimeline } from "../lib/state.mjs";

const event = { event: "listen_started", properties: { product: "contact_center", count: 3, nullable: null }, groups: { account: "acme" } };

test("condition grammar supports logical and scalar operators", () => {
  assert.equal(evaluateCondition({ all: [
    { path: "event", operator: "equals", value: "listen_started" },
    { any: [{ path: "properties.count", operator: "greater_than", value: 2 }, { path: "properties.product", operator: "equals", value: "other" }] },
    { not: { path: "properties.product", operator: "equals", value: "other" } },
  ] }, { event }).matched, true);
  assert.equal(evaluateCondition({ path: "properties.product", operator: "in", value: ["contact_center", "helpdesk"] }, { event }).matched, true);
  assert.equal(evaluateCondition({ path: "properties.nullable", operator: "exists" }, { event }).matched, true);
});

test("types are never coerced and missing differs from null", () => {
  assert.equal(evaluateCondition({ path: "properties.count", operator: "equals", value: "3" }, { event }).matched, false);
  assert.equal(evaluateCondition({ path: "properties.missing", operator: "exists" }, { event }).matched, false);
  assert.equal(evaluateCondition({ path: "properties.nullable", operator: "exists" }, { event }).matched, true);
  const incompatible = evaluateCondition({ path: "properties.product", operator: "greater_than", value: 2 }, { event });
  assert.equal(incompatible.matched, false);
  assert.equal(incompatible.warnings[0].code, "incompatible_property_type");
});

test("behavior and historical audience helpers use event and group contexts", () => {
  assert.equal(matchesBehavior(event, { condition: { path: "event", operator: "equals", value: "listen_started" } }).matched, true);
  const timeline = buildGroupTimeline([{ event: "$groupidentify", timestamp: "2026-01-01T00:00:00Z", properties: { $group_type: "account", $group_key: "acme", $group_set: { status: "active" } } }], "account");
  const result = matchesAudience("acme", { condition: { path: "group.status", operator: "equals", value: "active" } }, "2026-02-01T00:00:00Z", { timeline });
  assert.equal(result.matched, true);
});

test("unknown operators fail as configuration errors", () => {
  assert.throws(() => evaluateCondition({ path: "event", operator: "contains_magic", value: "x" }, { event }), /Unsupported operator/);
});

test("irrelevant failed branches do not leak property type warnings", () => {
  const callback = { event: "callback_requested", properties: { product: "contact_center" }, groups: { account: "acme" } };
  const versionedListen = {
    all: [
      { path: "event", operator: "equals", value: "listen_started" },
      { path: "properties.version", operator: "greater_than", value: 1 },
    ],
  };
  assert.deepEqual(evaluateCondition(versionedListen, { event: callback }).warnings, []);

  const either = {
    any: [
      { path: "properties.version", operator: "greater_than", value: 1 },
      { path: "event", operator: "equals", value: "callback_requested" },
    ],
  };
  const anyResult = evaluateCondition(either, { event: callback });
  assert.equal(anyResult.matched, true);
  assert.deepEqual(anyResult.warnings, []);

  const relevant = evaluateCondition(versionedListen, { event: { ...callback, event: "listen_started" } });
  assert.equal(relevant.matched, false);
  assert.equal(relevant.warnings[0].code, "incompatible_property_type");
});
