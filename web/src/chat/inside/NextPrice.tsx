// What the next question costs, said once and right under how full the room is. The AI keeps the talk at hand for some
// minutes and then reads all of it anew, which costs more: the amount changes at that moment by itself, and says why.
import { t } from "@/i18n";
import { useAgainAt } from "@/lib/useAgainAt";
import { cents, type Pays } from "./money";
import { nextCost, type Room } from "./room";

/** From here on a person asks why. */
const DEAR = 0.015;

export function NextPrice({ name, room, pays }: Readonly<{ name: string; room: Room; pays: Pays }>) {
  useAgainAt(room.cached_until ? [room.cached_until] : []);
  const next = nextCost(room);
  // Who paid for the last answer says nothing about the next one: its AI may have been changed since.
  if (next === null) return room.next_billing === "plan" ? <p className="text-sm">{t("room.next.plan")}</p> : null;
  // Why it is more stands there only when hz knows it: before the first answer, and once the moment has passed until
  // which its AI had the talk at hand. Without that moment the amount stands alone.
  const begins = pays === null;
  const after = room.cached_until !== null && Date.parse(room.cached_until) <= Date.now();
  const words =
    next < 0.005
      ? t("room.next.little")
      : (begins || after) && next >= DEAR
        ? [t("room.next.all", { money: cents(next), name }), after && t("room.next.after")].filter(Boolean).join(" ")
        : t("room.next.about", { money: cents(next) });
  return (
    <div className="flex flex-col gap-0.5">
      <p className="text-sm">{words}</p>
      <p className="text-xs text-muted-foreground">{t("room.next.reading")}</p>
    </div>
  );
}
