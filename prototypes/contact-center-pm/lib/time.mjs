const DAY = 86_400_000;

export function parseUtc(timestamp) {
  const match = typeof timestamp === "string" && timestamp.match(/^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{3}))?Z$/);
  if (!match) throw new TypeError(`Invalid UTC timestamp: ${timestamp}`);
  const value = Date.parse(timestamp);
  const canonical = `${match[1]}.${match[2] ?? "000"}Z`;
  if (!Number.isFinite(value) || new Date(value).toISOString() !== canonical) throw new TypeError(`Invalid UTC timestamp: ${timestamp}`);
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

export function inclusiveDateEnd(date) {
  if (typeof date !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new TypeError(`Invalid calendar date: ${date}`);
  const start = parseUtc(`${date}T00:00:00Z`);
  return iso(start + DAY);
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
