import { calculateAbandonment, calculateAdoption, calculateDepth, calculateStickiness } from "./metrics.mjs";
import { buildGroupTimeline } from "./state.mjs";
import { latestCompleteIsoWeek, rollingInterval } from "./time.mjs";

const supportedTypes = new Set(["adoption", "depth", "stickiness", "abandonment"]);

function keyed(items, label) {
  const map = new Map();
  for (const item of items ?? []) {
    if (!item?.key) throw new TypeError(`${label} requires a key`);
    if (map.has(item.key)) throw new TypeError(`Duplicate ${label.toLowerCase()} key: ${item.key}`);
    map.set(item.key, structuredClone(item));
  }
  return map;
}

export function createAnalyticsContext(dataset, definitions) {
  const behaviors = keyed(definitions.behaviors, "Behavior");
  const audiences = keyed(definitions.audiences, "Audience");
  const features = keyed(definitions.features, "Feature");
  const reports = keyed(definitions.reports, "Report");
  for (const feature of features.values()) {
    const behavior = behaviors.get(feature.behavior);
    if (!behavior) throw new TypeError(`Missing behavior ${feature.behavior} for feature ${feature.key}`);
    if (behavior.supporting) throw new TypeError(`Feature ${feature.key} cannot expose supporting behavior ${feature.behavior}`);
  }
  for (const report of reports.values()) {
    if (!supportedTypes.has(report.type)) throw new TypeError(`Unsupported report type: ${report.type}`);
    if (!audiences.has(report.audience)) throw new TypeError(`Missing audience ${report.audience} for report ${report.key}`);
  }
  return Object.freeze({ dataset, behaviors, audiences, features, reports, timeline: buildGroupTimeline(dataset.events, "account") });
}

function filteredAudience(audience, filters) {
  const conditions = [structuredClone(audience.condition)];
  if (filters.plan && filters.plan !== "all") conditions.push({ path: "group.contact_center_plan", operator: "equals", value: filters.plan });
  if (filters.segment && filters.segment !== "all") conditions.push({ path: "group.segment", operator: "equals", value: filters.segment });
  return { ...audience, condition: conditions.length === 1 ? conditions[0] : { all: conditions } };
}

const formulas = {
  adoption: "adopting eligible accounts / eligible accounts × 100",
  depth: "median qualifying events per adopting account",
  stickiness: "sticky current users / eligible accounts using the feature in the current complete week × 100",
  abandonment: "previous users with zero current usage / comparable previous users × 100",
};

const questions = {
  adoption: "How broadly has this feature been adopted by the selected account audience?",
  depth: "How intensely do adopting accounts use this feature?",
  stickiness: "Are accounts using the feature this week returning to it consistently?",
  abandonment: "Which previously active accounts now have no observed feature usage?",
};

export function runReport(reportKey, filters, context) {
  const report = context.reports.get(reportKey);
  if (!report) throw new TypeError(`Unknown report: ${reportKey}`);
  const feature = context.features.get(filters.feature);
  if (!feature) throw new TypeError(`Unknown feature: ${filters.feature}`);
  const behavior = context.behaviors.get(feature.behavior);
  const audienceKey = filters.audience ?? report.audience;
  const baseAudience = context.audiences.get(audienceKey);
  if (!baseAudience) throw new TypeError(`Unknown audience: ${audienceKey}`);
  const audience = filteredAudience(baseAudience, filters);
  const windowDays = filters.window_days ?? report.window_days;
  const interval = report.type === "stickiness" ? latestCompleteIsoWeek(filters.end) : rollingInterval(filters.end, windowDays);
  const input = {
    events: context.dataset.events,
    accounts: context.dataset.accounts,
    coverage: context.dataset.coverage,
    timeline: context.timeline,
    product: "contact_center",
    interval,
    behavior,
    audience,
    lookback_weeks: report.lookback_weeks,
    minimum_active_weeks: report.minimum_active_weeks,
  };
  const calculate = { adoption: calculateAdoption, depth: calculateDepth, stickiness: calculateStickiness, abandonment: calculateAbandonment }[report.type];
  return {
    report: { key: report.key, label: report.label, type: report.type, window_days: windowDays, lookback_weeks: report.lookback_weeks, minimum_active_weeks: report.minimum_active_weeks },
    feature: { key: feature.key, label: feature.label },
    behavior,
    audience: { ...audience, filters: { plan: filters.plan ?? "all", segment: filters.segment ?? "all" } },
    question: questions[report.type],
    formula: formulas[report.type],
    ...calculate(input),
  };
}

export function runFeatureLandscape(filters, context) {
  return [...context.features.values()].map((feature) => ({
    feature: { key: feature.key, label: feature.label },
    adoption: runReport("feature_adoption", { ...filters, feature: feature.key }, context),
    depth: runReport("feature_depth", { ...filters, feature: feature.key }, context),
    stickiness: runReport("feature_stickiness", { ...filters, feature: feature.key }, context),
    abandonment: runReport("feature_abandonment", { ...filters, feature: feature.key }, context),
  }));
}
