// Times that repeat go by the clock of the workspace (ADR 0251). Where this device's clock shows another time, a card
// that sets such a time says so in one line; where both show the same, whatever their zones are called, nothing.
import { usePlaces } from "@/api/queries";
import { t } from "@/i18n";
import { knownZone } from "@/lib/zoneTime";
import { zone as ownZone } from "./device";

const MINUTE = 60_000;

/** The minutes a zone's clock is from UTC at a moment. */
function minutesOf(zone: string, at: Date): number {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: zone,
    hourCycle: "h23",
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "numeric",
  }).formatToParts(at);
  const part = (type: string) => Number(parts.find((each) => each.type === type)?.value);
  const shown = Date.UTC(part("year"), part("month") - 1, part("day"), part("hour"), part("minute"));
  return Math.round((shown - Math.floor(at.getTime() / MINUTE) * MINUTE) / MINUTE);
}

/** "These times are on the workspace's clock, 1 h ahead of yours."; null where both show the same. */
export function whoseClock(workspace: string | undefined, own: string, at: Date = new Date()): string | null {
  if (!workspace || !own || !knownZone(workspace) || !knownZone(own)) return null;
  const apart = minutesOf(workspace, at) - minutesOf(own, at);
  if (apart === 0) return null;
  const [hours, rest] = [Math.floor(Math.abs(apart) / 60), Math.abs(apart) % 60];
  const much = [hours && t("places.hours", { count: hours }), rest && t("places.minutes", { count: rest })]
    .filter(Boolean)
    .join(" ");
  return t(apart > 0 ? "places.clockAhead" : "places.clockBehind", { much });
}

export function WhoseClock() {
  const said = whoseClock(usePlaces().data?.workspace.clock, ownZone());
  return said && <p className="text-xs text-muted-foreground">{said}</p>;
}
