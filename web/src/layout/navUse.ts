// Which entries of the navigation a person opens most, for the few places in a phone's bottom bar. Kept in this browser
// only, never sent anywhere; storage may be unavailable, then the first entries stand there.
const KEY = "hz.nav.used";
/** Reaching this halves every number, so a new habit overtakes an old one. */
const FULL = 40;

function uses(): Record<string, number> {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(KEY) ?? "{}");
    if (typeof saved !== "object" || saved === null) return {};
    return Object.fromEntries(
      Object.entries(saved).filter(([, count]) => typeof count === "number" && Number.isFinite(count) && count > 0),
    ) as Record<string, number>;
  } catch {
    return {};
  }
}

/** The person opened this entry, whichever way. */
export function noteUse(id: string): void {
  let counts = uses();
  counts[id] = (counts[id] ?? 0) + 1;
  if (counts[id] >= FULL)
    counts = Object.fromEntries(
      Object.entries(counts)
        .map(([key, count]) => [key, Math.floor(count / 2)] as const)
        .filter(([, count]) => count > 0),
    );
  try {
    localStorage.setItem(KEY, JSON.stringify(counts));
  } catch {
    // Not remembered.
  }
}

/** The `room` most used of `ids`, in the order given, so an entry keeps its place beside the others. */
export function mostUsed(ids: readonly string[], room: number): string[] {
  const counts = uses();
  const ranked = [...ids]
    .map((id, place) => ({ id, place, count: counts[id] ?? 0 }))
    .sort((left, right) => right.count - left.count || left.place - right.place)
    .slice(0, Math.max(0, room))
    .map(({ id }) => id);
  return ids.filter((id) => ranked.includes(id));
}
