// A card's values as people say them. Only a date changes its look: "2026-03-04T15:15" is "Wednesday 4 March, 15:15".
// The exact values, as they are sent, stand in the card's details.
import type { SchemaActionValue } from "@/api/client";
import { t } from "@/i18n";
import { fullMoment, timeOfDay } from "@/lib/dayTime";
import { ownZone } from "@/lib/ownZone";

const MOMENT = /^(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2})(?::00(?:\.0+)?)?(Z|[+-]\d{2}:?\d{2})?)?$/;

type Moment = { at: string; zone: string; timed: boolean };

/** The moment a value names; one without a zone is shown as it stands, for whoever wrote it meant that clock. */
function momentOf(value: string, zone: string): Moment | null {
  const [, day, time, offset] = MOMENT.exec(value.trim()) ?? [];
  if (!day) return null;
  const at = time ? `${day}T${time}:00${offset ?? "Z"}` : `${day}T12:00:00Z`;
  return Number.isNaN(Date.parse(at)) ? null : { at, zone: offset ? zone : "UTC", timed: Boolean(time) };
}

const dayOf = ({ at, zone }: Moment) => fullMoment(at, zone).replace(/, \d{2}:\d{2}$/, "");
const words = (moment: Moment) => (moment.timed ? fullMoment(moment.at, moment.zone) : dayOf(moment));

/** `guessed`: nobody said it, the Heinzel assumed it (an hz from before the field sends none). */
export type Value = SchemaActionValue & { guessed?: boolean };
export type Row = { name: string; value: string; own: boolean; guessed: boolean };

/** `values`, first those that say something: a start and an end on one day are one line. What is empty keeps its name and
 * hz's own word for it (ADR 0193), below the others. */
export function plainValues(values: readonly Value[], zone: string = ownZone()): Row[] {
  const moments = new Map(values.map((each) => [each.name, each.own ? null : momentOf(each.value, zone)]));
  const [start, end] = [moments.get("Start"), moments.get("End")];
  const together = start?.timed && end?.timed && start.zone === end.zone && dayOf(start) === dayOf(end);
  const rows = values
    .filter((each) => !each.own && !(together && each.name === "End"))
    .map((each) => {
      if (together && each.name === "Start")
        return {
          name: t("chat.card.when"),
          value: t("chat.card.fromTo", { from: words(start), to: timeOfDay(end.at, end.zone) }),
          own: false,
          guessed: values.some((one) => one.guessed && (one.name === "Start" || one.name === "End")),
        };
      const moment = moments.get(each.name);
      return {
        name: each.name,
        value: moment ? words(moment) : each.value,
        own: false,
        guessed: Boolean(each.guessed),
      };
    });
  return [
    ...rows,
    ...values.filter((each) => each.own).map(({ name, value }) => ({ name, value, own: true, guessed: false })),
  ];
}
