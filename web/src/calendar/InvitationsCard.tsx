// The invitations without an answer, in the calendar and its menu: nothing is lost here, whatever popped up or not. One
// at a time with Accept, Maybe and Decline, what the day looks like then, and the rest one click away. An Accept or
// Maybe goes out after five seconds, so that a slip can be undone; Decline shows first what the organiser gets.
import { ExternalLink } from "lucide-react";
import { useState } from "react";
import type { SchemaOpenInvitation } from "@/api/client";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { clock, dateLabel, dayKey } from "@/layout/agendaModel";
import { spanText } from "@/layout/calendarModel";
import { AnswerButtons } from "./answer";
import { httpsOnly, type MeetingCards, openUrl, soonText } from "./meetings";

const titleOf = (title: string | null | undefined) => title ?? t("calendar.invite.private");

/** What the day looks like at that time, in one line. */
export function dayText(day: SchemaOpenInvitation["day"], zone: string | null): string {
  const at = (epoch: number | null | undefined) => (epoch ? clock(epoch * 1000, zone) : "");
  const title = day.title ?? t("calendar.after.private");
  return t(`calendar.invite.day.${day.kind}`, { title, start: at(day.start), end: at(day.end) });
}

function whenText(item: SchemaOpenInvitation, cards: MeetingCards): string {
  const zone = cards.timezone ?? null;
  const day = dayKey(new Date(item.start * 1000), zone);
  const now = Date.parse(cards.now);
  const word =
    day === dayKey(new Date(now), zone)
      ? t("calendar.today")
      : day === dayKey(new Date(now + 24 * 3_600_000), zone)
        ? t("calendar.tomorrow")
        : dateLabel(day);
  const span = spanText(Math.round((item.end - item.start) / 60));
  return `${word} ${clock(item.start * 1000, zone)} – ${clock(item.end * 1000, zone)} · ${span}`;
}

function Row({ item, cards, act }: { item: SchemaOpenInvitation; cards: MeetingCards; act: boolean }) {
  const soon = soonText(item.start * 1000, Date.parse(cards.now));
  const zone = cards.timezone ?? null;
  const link = httpsOnly(item.url);
  const start = new Date(item.start * 1000).toISOString();
  const end = new Date(item.end * 1000).toISOString();
  const facts = [item.who ? t("calendar.invite.who", { who: item.who }) : null, item.where].filter(Boolean);
  return (
    <li className="min-w-0 space-y-1.5" aria-label={titleOf(item.title)}>
      <p className="text-[15px] font-semibold break-words">{titleOf(item.title)}</p>
      <p className="text-muted-foreground">{whenText(item, cards)}</p>
      {soon && <p className="font-medium text-warn">{soon}</p>}
      {facts.length > 0 && <p className="break-words text-muted-foreground">{facts.join(" · ")}</p>}
      {item.was && <p>{t("calendar.invite.moved", { from: clock(item.was * 1000, zone) })}</p>}
      <p className={item.day.kind === "overlaps" ? "text-warn" : undefined}>{dayText(item.day, zone)}</p>
      {item.repeats && <p className="text-muted-foreground">{t("calendar.invite.thisDate")}</p>}
      {cards.answerable && act && (
        <AnswerButtons
          undo
          zone={zone}
          event={{ id: item.event, title: titleOf(item.title), start, end, all_day: false, response: "pending" }}
        />
      )}
      {link && (item.repeats || !cards.answerable) && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="pointer-coarse:min-h-11"
          onClick={() => openUrl(link)}
        >
          <ExternalLink aria-hidden="true" />
          {item.repeats
            ? t("calendar.invite.series", { calendar: cards.web_label ?? t("calendar.title") })
            : t("calendar.invite.open", { calendar: cards.web_label ?? t("calendar.title") })}
        </Button>
      )}
    </li>
  );
}

/** `act`: the cards are fresh, so an invitation can be answered from here. */
export function InvitationsCard({ cards, act = true }: { cards: MeetingCards; act?: boolean }) {
  const [all, setAll] = useState(false);
  // The one that is asked about on a card of its own already is not asked twice.
  const items = (cards.invitations ?? []).filter((item) => item.event !== cards.asked?.event.id);
  if (items.length === 0) return null;
  const overlaps = items.filter((item) => item.day.kind === "overlaps").length;
  const heading = [
    items.length === 1 ? t("calendar.invite.one") : t("calendar.invite.many", { count: items.length }),
    overlaps > 0 && items.length > 1 ? t("calendar.invite.overlaps", { count: overlaps }) : null,
  ]
    .filter(Boolean)
    .join(", ");
  return (
    <section aria-label={heading} className="space-y-1.5">
      <p className="text-[13px] font-medium tracking-wide uppercase">{heading}</p>
      <div className="min-w-0 space-y-3 rounded-xl border border-dashed border-muted-foreground p-3 text-sm">
        <ul className="space-y-4">
          {(all ? items : items.slice(0, 1)).map((item) => (
            <Row key={item.id} item={item} cards={cards} act={act} />
          ))}
        </ul>
        {items.length > 1 && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-expanded={all}
            className="pointer-coarse:min-h-11"
            onClick={() => setAll(!all)}
          >
            {all ? t("calendar.invite.less") : t("calendar.invite.more", { count: items.length - 1 })}
          </Button>
        )}
      </div>
    </section>
  );
}
