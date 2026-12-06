import { groupStateAt } from "./state.mjs";

const MISSING = Symbol("missing");

function readPath(path, context) {
  const [root, ...parts] = path.split(".");
  let value = root === "event" && parts.length === 0 ? context.event?.event
    : root === "properties" ? context.event?.properties
      : root === "groups" ? context.event?.groups
        : root === "group" ? context.group
          : MISSING;
  for (const part of parts) {
    if (value === MISSING || value === null || typeof value !== "object" || !Object.hasOwn(value, part)) return MISSING;
    value = value[part];
  }
  return value === undefined ? MISSING : value;
}

const result = (matched, reasons = [], warnings = []) => ({ matched, reasons, warnings });

export function evaluateCondition(condition, context) {
  if (condition.all) {
    const reasons = [];
    const warnings = [];
    for (const child of condition.all) {
      const evaluated = evaluateCondition(child, context);
      reasons.push(...evaluated.reasons);
      warnings.push(...evaluated.warnings);
      if (!evaluated.matched) return result(false, reasons, warnings);
    }
    return result(true, reasons, warnings);
  }
  if (condition.any) {
    const failures = [];
    for (const child of condition.any) {
      const evaluated = evaluateCondition(child, context);
      if (evaluated.matched) return result(true, [], evaluated.warnings);
      failures.push(evaluated);
    }
    return result(false, failures.flatMap(({ reasons }) => reasons), failures.flatMap(({ warnings }) => warnings));
  }
  if (condition.not) {
    const child = evaluateCondition(condition.not, context);
    return result(!child.matched, child.reasons, child.warnings);
  }

  const actual = readPath(condition.path, context);
  const expected = condition.value;
  let matched;
  const warnings = [];
  switch (condition.operator) {
    case "equals": matched = actual !== MISSING && Object.is(actual, expected); break;
    case "not_equals": matched = actual !== MISSING && !Object.is(actual, expected); break;
    case "in": matched = actual !== MISSING && Array.isArray(expected) && expected.some((item) => Object.is(item, actual)); break;
    case "exists": matched = actual !== MISSING; break;
    case "greater_than":
    case "greater_than_or_equal":
    case "less_than":
    case "less_than_or_equal": {
      if (typeof actual !== "number" || typeof expected !== "number") {
        matched = false;
        warnings.push({ code: "incompatible_property_type", path: condition.path, expected: "number", observed: actual === MISSING ? "missing" : typeof actual });
      } else if (condition.operator === "greater_than") matched = actual > expected;
      else if (condition.operator === "greater_than_or_equal") matched = actual >= expected;
      else if (condition.operator === "less_than") matched = actual < expected;
      else matched = actual <= expected;
      break;
    }
    default: throw new TypeError(`Unsupported operator: ${condition.operator}`);
  }
  return result(matched, matched ? [] : [`${condition.path} did not satisfy ${condition.operator}`], warnings);
}

export function matchesBehavior(event, behavior) {
  return evaluateCondition(behavior.condition, { event });
}

export function matchesAudience(accountKey, audience, asOfExclusive, context) {
  const group = groupStateAt(context.timeline, accountKey, asOfExclusive);
  if (Object.keys(group).length === 0) return result(false, ["No historical group state was available"], [{ code: "historical_state_unavailable", account: accountKey }]);
  return evaluateCondition(audience.condition, { group });
}
