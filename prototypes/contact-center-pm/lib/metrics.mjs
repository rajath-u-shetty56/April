import { matchesAudience, matchesBehavior } from "./conditions.mjs";
import { coverageForInterval } from "./state.mjs";
import { containsTimestamp, previousEqualInterval, previousIsoWeeks } from "./time.mjs";

function eligibleAccounts(input, asOf = input.interval.end) {
  return input.accounts.map(({ key }) => key).filter((key) => matchesAudience(key, input.audience, asOf, { timeline: input.timeline }).matched).sort();
}

function qualifyingEvents(input, interval = input.interval) {
  const events = [];
  let missingAccountContext = 0;
  const behaviorWarnings = [];
  for (const event of input.events) {
    if (event.event === "$groupidentify" || !containsTimestamp(interval, event.timestamp)) continue;
    const match = matchesBehavior(event, input.behavior);
    behaviorWarnings.push(...match.warnings);
    if (!match.matched) continue;
    const account = event.groups?.account;
    if (typeof account !== "string" || account.length === 0) missingAccountContext += 1;
    else events.push({ event, account });
  }
  return { events, missingAccountContext, behaviorWarnings };
}

function reliability(input, interval = input.interval) {
  const coverage = coverageForInterval(input.coverage ?? [], input.product, interval);
  return {
    coverage,
    warnings: coverage.state === "complete" ? [] : [{ code: "incomplete_coverage", state: coverage.state, message: "Observed usage may be understated because instrumentation coverage is incomplete." }],
  };
}

function baseResult(input, value, population, evidence, exclusions, warnings, interval = input.interval) {
  return { value, period: interval, population, evidence, exclusions, warnings };
}

export function calculateAdoption(input) {
  const eligible = eligibleAccounts(input);
  const eligibleSet = new Set(eligible);
  const { events, missingAccountContext, behaviorWarnings } = qualifyingEvents(input);
  const adopting = [...new Set(events.filter(({ account }) => eligibleSet.has(account)).map(({ account }) => account))].sort();
  const reliabilityResult = reliability(input);
  const value = eligible.length === 0 ? null : (adopting.length / eligible.length) * 100;
  return baseResult(input, value, { numerator: adopting.length, denominator: eligible.length }, {
    eligible_accounts: eligible,
    adopting_accounts: adopting,
    observed_event_count: events.filter(({ account }) => eligibleSet.has(account)).length,
  }, { missing_account_context: missingAccountContext }, [...reliabilityResult.warnings, ...behaviorWarnings]);
}

function median(values) {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

export function calculateDepth(input) {
  const eligible = new Set(eligibleAccounts(input));
  const { events, missingAccountContext, behaviorWarnings } = qualifyingEvents(input);
  const counts = {};
  for (const { account } of events) if (eligible.has(account)) counts[account] = (counts[account] ?? 0) + 1;
  const entries = Object.entries(counts).sort(([left], [right]) => left.localeCompare(right));
  const maximum = entries.reduce((current, [account, count]) => !current || count > current.count ? { account, count } : current, null);
  const reliabilityResult = reliability(input);
  return baseResult(input, median(entries.map(([, count]) => count)), { adopting_accounts: entries.length }, {
    counts_by_account: Object.fromEntries(entries),
    maximum,
  }, { missing_account_context: missingAccountContext }, [...reliabilityResult.warnings, ...behaviorWarnings]);
}

export function calculateStickiness(input) {
  const lookbackWeeks = input.lookback_weeks;
  const minimumActiveWeeks = input.minimum_active_weeks;
  if (!Number.isInteger(lookbackWeeks) || !Number.isInteger(minimumActiveWeeks)) throw new TypeError("Stickiness thresholds must be integers");
  const lookbacks = previousIsoWeeks(input.interval, lookbackWeeks);
  const eligible = eligibleAccounts(input);
  const current = qualifyingEvents(input, input.interval);
  const currentAccounts = new Set(current.events.map(({ account }) => account));
  const weeklySets = lookbacks.map((interval) => new Set(qualifyingEvents(input, interval).events.map(({ account }) => account)));
  const activityByAccount = {};
  const sticky = [];
  for (const account of eligible) {
    const lookbackActiveWeeks = weeklySets.filter((set) => set.has(account)).length;
    activityByAccount[account] = { active_in_current_week: currentAccounts.has(account), lookback_active_weeks: lookbackActiveWeeks };
    if (currentAccounts.has(account) && lookbackActiveWeeks >= minimumActiveWeeks) sticky.push(account);
  }
  const fullInterval = { start: lookbacks.at(-1)?.start ?? input.interval.start, end: input.interval.end };
  const reliabilityResult = reliability(input, fullInterval);
  return baseResult(input, eligible.length ? sticky.length / eligible.length * 100 : null, { numerator: sticky.length, denominator: eligible.length }, {
    sticky_accounts: sticky,
    eligible_accounts: eligible,
    activity_by_account: activityByAccount,
    current_week: input.interval,
    lookback_weeks: lookbacks,
    minimum_active_weeks: minimumActiveWeeks,
  }, { missing_account_context: current.missingAccountContext }, reliabilityResult.warnings, input.interval);
}

export function calculateAbandonment(input) {
  const currentInterval = input.interval;
  const previousPeriod = previousEqualInterval(currentInterval);
  const previousEligible = new Set(eligibleAccounts({ ...input, interval: previousPeriod }, previousPeriod.end));
  const currentEligible = new Set(eligibleAccounts(input, currentInterval.end));
  const previousUsage = qualifyingEvents(input, previousPeriod);
  const currentUsage = qualifyingEvents(input, currentInterval);
  const previousUsers = new Set(previousUsage.events.map(({ account }) => account));
  const currentUsers = new Set(currentUsage.events.map(({ account }) => account));
  const comparable = [...previousEligible].filter((account) => currentEligible.has(account) && previousUsers.has(account)).sort();
  const abandoned = comparable.filter((account) => !currentUsers.has(account));
  const lostEligibility = [...previousEligible].filter((account) => !currentEligible.has(account) && previousUsers.has(account)).sort();
  const reliabilityResult = reliability(input, { start: previousPeriod.start, end: currentInterval.end });
  return baseResult(input, comparable.length ? abandoned.length / comparable.length * 100 : null, { numerator: abandoned.length, denominator: comparable.length }, {
    abandoned_accounts: abandoned,
    comparable_previous_users: comparable,
    lost_eligibility: lostEligibility,
    previous_period: previousPeriod,
    current_period: currentInterval,
  }, { missing_account_context: previousUsage.missingAccountContext + currentUsage.missingAccountContext }, reliabilityResult.warnings, currentInterval);
}
