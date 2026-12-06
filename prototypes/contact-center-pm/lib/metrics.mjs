import { matchesAudience, matchesBehavior } from "./conditions.mjs";
import { coverageForInterval } from "./state.mjs";
import { containsTimestamp, previousEqualInterval, previousIsoWeeks } from "./time.mjs";

function eligibleAccountResult(input, asOf = input.interval.end) {
  const accounts = [];
  const warnings = [];
  for (const { key } of input.accounts) {
    const match = matchesAudience(key, input.audience, asOf, { timeline: input.timeline });
    warnings.push(...match.warnings);
    if (match.matched) accounts.push(key);
  }
  return { accounts: accounts.sort(), warnings };
}

function qualifyingEvents(input, interval = input.interval) {
  const events = [];
  const knownAccounts = new Set(input.accounts.map(({ key }) => key));
  const exclusions = { missing_account: 0, unknown_account: 0, wrong_product: 0, incompatible_property_type: 0, outside_audience: 0 };
  const behaviorWarnings = [];
  for (const event of input.events) {
    if (event.event === "$groupidentify" || !containsTimestamp(interval, event.timestamp)) continue;
    const match = matchesBehavior(event, input.behavior);
    behaviorWarnings.push(...match.warnings);
    exclusions.incompatible_property_type += match.warnings.filter(({ code }) => code === "incompatible_property_type").length;
    if (!match.matched) continue;
    if (event.properties?.product !== input.product) { exclusions.wrong_product += 1; continue; }
    const account = event.groups?.account;
    if (typeof account !== "string" || account.length === 0) exclusions.missing_account += 1;
    else if (!knownAccounts.has(account)) exclusions.unknown_account += 1;
    else events.push({ event, account });
  }
  return { events, exclusions, behaviorWarnings };
}

function reliability(input, interval = input.interval) {
  const coverage = coverageForInterval(input.coverage ?? [], input.product, interval);
  return {
    coverage,
    warnings: coverage.state === "complete" ? [] : [{ code: "incomplete_coverage", state: coverage.state, message: "Observed usage may be understated because instrumentation coverage is incomplete." }],
  };
}

function baseResult(input, value, population, evidence, exclusions, warnings, interval = input.interval, coverage = reliability(input, interval).coverage) {
  return { value, period: interval, population, evidence, exclusions, warnings, coverage };
}

function mergeExclusions(...items) {
  const merged = { missing_account: 0, unknown_account: 0, wrong_product: 0, incompatible_property_type: 0, outside_audience: 0 };
  for (const item of items) for (const key of Object.keys(merged)) merged[key] += item?.[key] ?? 0;
  return merged;
}

export function calculateAdoption(input) {
  const eligibility = eligibleAccountResult(input);
  const eligible = eligibility.accounts;
  const eligibleSet = new Set(eligible);
  const qualified = qualifyingEvents(input);
  const { events, behaviorWarnings } = qualified;
  qualified.exclusions.outside_audience = events.filter(({ account }) => !eligibleSet.has(account)).length;
  const adopting = [...new Set(events.filter(({ account }) => eligibleSet.has(account)).map(({ account }) => account))].sort();
  const reliabilityResult = reliability(input);
  const value = eligible.length === 0 ? null : (adopting.length / eligible.length) * 100;
  return baseResult(input, value, { numerator: adopting.length, denominator: eligible.length }, {
    eligible_accounts: eligible,
    adopting_accounts: adopting,
    observed_event_count: events.filter(({ account }) => eligibleSet.has(account)).length,
  }, qualified.exclusions, [...reliabilityResult.warnings, ...eligibility.warnings, ...behaviorWarnings], input.interval, reliabilityResult.coverage);
}

function median(values) {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

export function calculateDepth(input) {
  const eligibility = eligibleAccountResult(input);
  const eligible = new Set(eligibility.accounts);
  const qualified = qualifyingEvents(input);
  const { events, behaviorWarnings } = qualified;
  qualified.exclusions.outside_audience = events.filter(({ account }) => !eligible.has(account)).length;
  const counts = {};
  for (const { account } of events) if (eligible.has(account)) counts[account] = (counts[account] ?? 0) + 1;
  const entries = Object.entries(counts).sort(([left], [right]) => left.localeCompare(right));
  const maximum = entries.reduce((current, [account, count]) => !current || count > current.count ? { account, count } : current, null);
  const reliabilityResult = reliability(input);
  return baseResult(input, median(entries.map(([, count]) => count)), { adopting_accounts: entries.length }, {
    counts_by_account: Object.fromEntries(entries),
    maximum,
  }, qualified.exclusions, [...reliabilityResult.warnings, ...eligibility.warnings, ...behaviorWarnings], input.interval, reliabilityResult.coverage);
}

export function calculateStickiness(input) {
  const lookbackWeeks = input.lookback_weeks;
  const minimumActiveWeeks = input.minimum_active_weeks;
  if (!Number.isInteger(lookbackWeeks) || !Number.isInteger(minimumActiveWeeks)) throw new TypeError("Stickiness thresholds must be integers");
  const lookbacks = previousIsoWeeks(input.interval, lookbackWeeks);
  const eligibility = eligibleAccountResult(input);
  const eligible = eligibility.accounts;
  const eligibleSet = new Set(eligible);
  const current = qualifyingEvents(input, input.interval);
  const lookbackResults = lookbacks.map((interval) => qualifyingEvents(input, interval));
  const currentAccounts = new Set(current.events.filter(({ account }) => eligibleSet.has(account)).map(({ account }) => account));
  const weeklySets = lookbackResults.map(({ events }) => new Set(events.filter(({ account }) => eligibleSet.has(account)).map(({ account }) => account)));
  const activityByAccount = {};
  const sticky = [];
  for (const account of [...currentAccounts].sort()) {
    const lookbackActiveWeeks = weeklySets.filter((set) => set.has(account)).length;
    activityByAccount[account] = { active_in_current_week: currentAccounts.has(account), lookback_active_weeks: lookbackActiveWeeks };
    if (currentAccounts.has(account) && lookbackActiveWeeks >= minimumActiveWeeks) sticky.push(account);
  }
  const fullInterval = { start: lookbacks.at(-1)?.start ?? input.interval.start, end: input.interval.end };
  const reliabilityResult = reliability(input, fullInterval);
  const exclusions = mergeExclusions(current.exclusions, ...lookbackResults.map(({ exclusions }) => exclusions));
  exclusions.outside_audience = [current, ...lookbackResults].flatMap(({ events }) => events).filter(({ account }) => !eligibleSet.has(account)).length;
  const behaviorWarnings = [current, ...lookbackResults].flatMap(({ behaviorWarnings }) => behaviorWarnings);
  return baseResult(input, currentAccounts.size ? sticky.length / currentAccounts.size * 100 : null, { numerator: sticky.length, denominator: currentAccounts.size }, {
    sticky_accounts: sticky,
    eligible_accounts: eligible,
    current_active_accounts: [...currentAccounts].sort(),
    activity_by_account: activityByAccount,
    current_week: input.interval,
    lookback_weeks: lookbacks,
    minimum_active_weeks: minimumActiveWeeks,
  }, exclusions, [...reliabilityResult.warnings, ...eligibility.warnings, ...behaviorWarnings], input.interval, reliabilityResult.coverage);
}

export function calculateAbandonment(input) {
  const currentInterval = input.interval;
  const previousPeriod = previousEqualInterval(currentInterval);
  const previousEligibility = eligibleAccountResult({ ...input, interval: previousPeriod }, previousPeriod.end);
  const currentEligibility = eligibleAccountResult(input, currentInterval.end);
  const previousEligible = new Set(previousEligibility.accounts);
  const currentEligible = new Set(currentEligibility.accounts);
  const previousUsage = qualifyingEvents(input, previousPeriod);
  const currentUsage = qualifyingEvents(input, currentInterval);
  const previousUsers = new Set(previousUsage.events.map(({ account }) => account));
  const currentUsers = new Set(currentUsage.events.map(({ account }) => account));
  const comparable = [...previousEligible].filter((account) => currentEligible.has(account) && previousUsers.has(account)).sort();
  const abandoned = comparable.filter((account) => !currentUsers.has(account));
  const lostEligibility = [...previousEligible].filter((account) => !currentEligible.has(account) && previousUsers.has(account)).sort();
  const reliabilityResult = reliability(input, { start: previousPeriod.start, end: currentInterval.end });
  const exclusions = mergeExclusions(previousUsage.exclusions, currentUsage.exclusions);
  exclusions.outside_audience = previousUsage.events.filter(({ account }) => !previousEligible.has(account)).length + currentUsage.events.filter(({ account }) => !currentEligible.has(account)).length;
  return baseResult(input, comparable.length ? abandoned.length / comparable.length * 100 : null, { numerator: abandoned.length, denominator: comparable.length }, {
    abandoned_accounts: abandoned,
    comparable_previous_users: comparable,
    lost_eligibility: lostEligibility,
    previous_period: previousPeriod,
    current_period: currentInterval,
  }, exclusions, [...reliabilityResult.warnings, ...previousEligibility.warnings, ...currentEligibility.warnings, ...previousUsage.behaviorWarnings, ...currentUsage.behaviorWarnings], currentInterval, reliabilityResult.coverage);
}
