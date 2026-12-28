// Every time in the app is on the 24-hour clock ("08:44", "20:45"), whatever the locale or the place. This is the one
// formatter; screens never call toLocaleTimeString or ask Intl for a 12-hour clock.

const known = new Map<string, boolean>();
/** Whether this browser knows the time zone: its list is its own, and a zone the server accepts may be missing. */
export function knownZone(zone: string | undefined): boolean {
  if (zone === undefined) return true;
  let found = known.get(zone);
  if (found === undefined) {
    try {
      new Intl.DateTimeFormat("en-GB", { timeZone: zone });
      found = true;
    } catch {
      found = false;
    }
    known.set(zone, found);
  }
  return found;
}

const formatters = new Map<string, Intl.DateTimeFormat>();
/**
 * Kept for each zone: a browser needs longer to make one than to draw the message that shows its time. Not without a
 * zone, for a computer that travels changes its own.
 */
function formatter(zone: string | undefined, seconds: boolean): Intl.DateTimeFormat {
  const id = `${zone}|${seconds}`;
  const made =
    formatters.get(id) ??
    new Intl.DateTimeFormat("en-GB", {
      timeZone: zone,
      hour: "2-digit",
      minute: "2-digit",
      second: seconds ? "2-digit" : undefined,
      hourCycle: "h23",
    });
  if (zone) formatters.set(id, made);
  return made;
}

/** `date`'s time of day as 17:04 in `zone` (this machine's by default); empty in a zone this browser doesn't know. */
export function zoneTime(date: Date, zone?: string): string {
  if (!knownZone(zone)) return "";
  return formatter(zone, false).format(date).replace(/^24/, "00");
}

/** `date`'s time of day as 17:04:09 in `zone` (this machine's by default); empty in a zone this browser doesn't know. */
export function zoneClock(date: Date, zone?: string): string {
  if (!knownZone(zone)) return "";
  return formatter(zone, true).format(date).replace(/^24/, "00");
}

/** A whole hour (0–24) of the working day: "09:00", "18:00". */
export function zoneHour(hour: number, _zone?: string): string {
  return `${String(hour).padStart(2, "0")}:00`;
}

/** `date` as day and time of day in `zone` (this machine's by default): "Nov 22, 2026, 05:31"; empty as above. */
export function zoneDateTime(date: Date, zone?: string): string {
  if (!knownZone(zone)) return "";
  const day = date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric", timeZone: zone });
  return `${day}, ${zoneTime(date, zone)}`;
}

/** Older servers report installation dates without a time or time zone. */
export function installedTime(value: string): string {
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return new Date(`${value}T00:00:00Z`).toLocaleDateString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
      timeZone: "UTC",
    });
  }
  return zoneDateTime(new Date(value));
}
