const DAY = 86_400_000;

export function parseUtc(timestamp) {
  if (typeof timestamp !== "string" || !/(Z|[+-]\d\d:\d\d)$/.test(timestamp)) throw new TypeError(`Invalid UTC timestamp: ${timestamp}`);
  const value = Date.parse(timestamp);
  if (!Number.isFinite(value)) throw new TypeError(`Invalid UTC timestamp: ${timestamp}`);
  return value;
}

const iso = (value) => new Date(value).toISOString();

export function containsTimestamp(interval, timestamp) {
  const value = parseUtc(timestamp);
  return value >= parseUtc(interval.start) && value < parseUtc(interval.end);
}

export function rollingInterval(endExclusive, dayCount) {
  if (!Number.isInteger(dayCount) || dayCount <= 0) throw new RangeError("dayCount must be a positive integer");
  const end = parseUtc(endExclusive);
  return { start: iso(end - dayCount * DAY), end: iso(end) };
}

export function previousEqualInterval(interval) {
  const start = parseUtc(interval.start);
  const end = parseUtc(interval.end);
  return { start: iso(start - (end - start)), end: iso(start) };
}

export function latestCompleteIsoWeek(endExclusive) {
  const end = new Date(parseUtc(endExclusive));
  const day = end.getUTCDay() || 7;
  const currentMonday = Date.UTC(end.getUTCFullYear(), end.getUTCMonth(), end.getUTCDate() - day + 1);
  return { start: iso(currentMonday - 7 * DAY), end: iso(currentMonday) };
}

export function previousIsoWeeks(currentWeek, count) {
  const start = parseUtc(currentWeek.start);
  return Array.from({ length: count }, (_, index) => ({
    start: iso(start - (index + 1) * 7 * DAY),
    end: iso(start - index * 7 * DAY),
  }));
}
