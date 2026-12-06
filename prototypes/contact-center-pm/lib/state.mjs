import { parseUtc } from "./time.mjs";

export function buildGroupTimeline(events, groupType) {
  const timeline = new Map();
  for (const event of events) {
    const properties = event.properties ?? {};
    if (event.event !== "$groupidentify" || properties.$group_type !== groupType) continue;
    const key = properties.$group_key;
    if (typeof key !== "string" || !properties.$group_set || typeof properties.$group_set !== "object") continue;
    const changes = timeline.get(key) ?? [];
    changes.push({ timestamp: event.timestamp, properties: structuredClone(properties.$group_set) });
    timeline.set(key, changes);
  }
  for (const changes of timeline.values()) changes.sort((a, b) => parseUtc(a.timestamp) - parseUtc(b.timestamp));
  return timeline;
}

export function groupStateAt(timeline, groupKey, asOfExclusive) {
  const endpoint = parseUtc(asOfExclusive);
  const state = {};
  for (const change of timeline.get(groupKey) ?? []) {
    if (parseUtc(change.timestamp) >= endpoint) break;
    Object.assign(state, change.properties);
  }
  return state;
}

export function coverageForInterval(coverage, product, interval) {
  const start = parseUtc(interval.start);
  const end = parseUtc(interval.end);
  const relevant = coverage
    .filter((item) => item.product === product && parseUtc(item.end) > start && parseUtc(item.start) < end)
    .sort((a, b) => parseUtc(a.start) - parseUtc(b.start));

  const covered = [];
  const uncovered = [];
  let cursor = start;
  let hasPartial = false;
  for (const item of relevant) {
    const itemStart = Math.max(start, parseUtc(item.start));
    const itemEnd = Math.min(end, parseUtc(item.end));
    if (itemStart > cursor) uncovered.push({ start: new Date(cursor).toISOString(), end: new Date(itemStart).toISOString() });
    if (itemEnd > itemStart) {
      covered.push({ start: new Date(itemStart).toISOString(), end: new Date(itemEnd).toISOString(), state: item.state, note: item.note });
      if (item.state !== "complete") hasPartial = true;
      cursor = Math.max(cursor, itemEnd);
    }
  }
  if (cursor < end) uncovered.push({ start: new Date(cursor).toISOString(), end: new Date(end).toISOString() });
  return { state: uncovered.length === 0 && !hasPartial ? "complete" : covered.length === 0 ? "missing" : "partial", covered, uncovered };
}
