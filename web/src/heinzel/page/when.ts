// A time on the Heinzel's page in words a person reads at a glance: "Thu 14:00", or the date when it is further away.
import { zoneTime } from "@/lib/zoneTime";

const WEEK = 6 * 24 * 60 * 60 * 1000;
const NEAR = new Intl.DateTimeFormat("en-GB", { weekday: "short" });
const FAR = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });

export function when(iso: string | null | undefined, now: Date = new Date()): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return Math.abs(date.getTime() - now.getTime()) < WEEK
    ? `${NEAR.format(date)} ${zoneTime(date)}`
    : `${FAR.format(date)}, ${zoneTime(date)}`;
}
