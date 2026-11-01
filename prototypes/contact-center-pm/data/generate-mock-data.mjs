import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const DAY = 86_400_000;
const START = Date.parse("2026-06-01T00:00:00.000Z");
const END = Date.parse("2026-10-01T00:00:00.000Z");

const accountSpecs = [
  ["acme", "Enterprise", "enterprise", 3],
  ["bravo", "Mid-market", "growth", 2],
  ["charlie", "SMB", "basic", 1],
  ["delta", "Enterprise", "enterprise", 2],
  ["echo", "Mid-market", "growth", 2],
  ["foxtrot", "SMB", "basic", 1],
  ["golf", "Enterprise", "enterprise", 12],
  ["hotel", "Mid-market", "growth", 0],
  ["india", "SMB", "basic", 2],
  ["juliet", "Enterprise", "enterprise", 3],
  ["kilo", "Mid-market", "growth", 2],
  ["lima", "SMB", "basic", 1],
];

const featureEvents = [
  "call_transfer_initiated",
  "callback_requested",
  "listen_started",
  "whisper_started",
  "barge_started",
  "call_summary_generated",
];

function iso(value) {
  return new Date(value).toISOString();
}

function stableId(index) {
  return `00000000-0000-4000-8000-${String(index).padStart(12, "0")}`;
}

export function generateDataset() {
  let sequence = 1;
  const events = [];
  const add = (event, timestamp, distinctId, groups, properties = {}) => {
    events.push({ id: stableId(sequence++), event, timestamp: iso(timestamp), distinct_id: distinctId, groups, properties });
  };

  const accounts = accountSpecs.map(([key, segment, initialPlan]) => ({
    key,
    name: `${key[0].toUpperCase()}${key.slice(1)} Inc.`,
    segment,
    plan: key === "echo" ? "enterprise" : initialPlan,
    status: key === "kilo" ? "cancelled" : "active",
  }));

  for (const [key, segment, plan] of accountSpecs) {
    add("$groupidentify", START, `system:${key}`, { account: key }, {
      $group_type: "account",
      $group_key: key,
      $group_set: { account_name: `${key[0].toUpperCase()}${key.slice(1)} Inc.`, segment, contact_center_plan: plan, contact_center_status: "active" },
      product: "contact_center",
    });
  }

  // Explicit lifecycle changes ensure historical state, not latest state, drives analysis.
  add("$groupidentify", Date.parse("2026-08-20T00:00:00Z"), "system:echo", { account: "echo" }, {
    $group_type: "account", $group_key: "echo", $group_set: { contact_center_plan: "enterprise" }, product: "contact_center",
  });
  add("$groupidentify", Date.parse("2026-09-10T00:00:00Z"), "system:kilo", { account: "kilo" }, {
    $group_type: "account", $group_key: "kilo", $group_set: { contact_center_status: "cancelled" }, product: "contact_center",
  });

  for (let day = 0; START + day * DAY < END; day += 1) {
    const timestamp = START + day * DAY + 10 * 3_600_000;
    accountSpecs.forEach(([key, , , volume], accountIndex) => {
      // One deterministic activity day per week keeps the fixture readable while
      // still supporting complete-week stickiness and 30-day comparisons.
      if (volume === 0 || day % 7 !== accountIndex % 7) return;
      if (key === "delta" && day >= 75) return; // clear abandonment scenario
      if (key === "kilo" && day >= 101) return;
      const daily = key === "golf" ? 8 : Math.min(volume, 3);
      for (let call = 0; call < daily; call += 1) {
        const at = timestamp + call * 60_000;
        const agent = `${key}:agent-${(call + day) % 4 + 1}`;
        const callId = `${key}-${day}-${call}`;
        add("call_initiated", at, agent, { account: key }, { product: "contact_center", call_id: callId, direction: call % 2 ? "inbound" : "outbound", version: 1 });
        add("call_connected", at + 10_000, agent, { account: key }, { product: "contact_center", call_id: callId, version: 1 });
        if ((day + call) % 5 === 0) {
          add("call_transfer_initiated", at + 20_000, agent, { account: key }, { product: "contact_center", call_id: callId, version: 1 });
          if ((day + call) % 10 !== 0) add("call_transfer_completed", at + 25_000, agent, { account: key }, { product: "contact_center", call_id: callId, version: 1 });
        }
        if ((day + call) % 7 === 0) {
          add("callback_requested", at + 30_000, agent, { account: key }, { product: "contact_center", call_id: callId, version: 1 });
          if ((day + accountIndex) % 3 !== 0) add("callback_fulfilled", at + DAY, agent, { account: key }, { product: "contact_center", call_id: callId, version: 1 });
        }
        const feature = featureEvents[(day + call + accountIndex) % featureEvents.length];
        const version = feature === "call_summary_generated" && day >= 70 ? 2 : 1;
        const extra = version === 2 ? { model: "summary-v2", language: "en" } : {};
        add(feature, at + 40_000, agent, { account: key }, { product: "contact_center", call_id: callId, version, ...extra });
        add("call_ended", at + 480_000, agent, { account: key }, { product: "contact_center", call_id: callId, duration_seconds: 470, version: 1 });
      }
    });
  }

  // A malformed producer event is retained so the prototype can show an explicit exclusion.
  add("listen_started", Date.parse("2026-09-15T12:00:00Z"), "unknown-agent", {}, { product: "contact_center", version: 1 });
  // Exact boundaries pin half-open 30-day behavior: start included, end excluded.
  add("listen_started", Date.parse("2026-09-01T00:00:00Z"), "acme:boundary-start", { account: "acme" }, { product: "contact_center", version: 1, boundary: "start" });
  add("listen_started", END, "acme:boundary-end", { account: "acme" }, { product: "contact_center", version: 1, boundary: "end" });

  events.sort((a, b) => a.timestamp.localeCompare(b.timestamp) || a.id.localeCompare(b.id));
  return {
    metadata: {
      generated_at: "2026-10-01T00:00:00.000Z",
      period_start: iso(START),
      period_end: iso(END),
      timezone: "UTC",
      scenarios: [
        { key: "outlier_depth", account: "golf" },
        { key: "abandonment", account: "delta" },
        { key: "entitled_without_usage", account: "hotel" },
        { key: "historical_usage_without_current_entitlement", account: "kilo" },
        { key: "missing_account_context", event: "listen_started" },
        { key: "event_version_evolution", event: "call_summary_generated" },
        { key: "incomplete_coverage", product: "contact_center" },
        { key: "boundary_time", event: "listen_started" },
      ],
    },
    accounts,
    events,
    coverage: [
      { product: "contact_center", start: iso(START), end: "2026-09-20T00:00:00.000Z", state: "complete" },
      { product: "contact_center", start: "2026-09-20T00:00:00.000Z", end: iso(END), state: "partial", note: "One producer was intermittently unavailable." },
    ],
  };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  writeFileSync(new URL("./mock-data.json", import.meta.url), `${JSON.stringify(generateDataset(), null, 2)}\n`);
}
