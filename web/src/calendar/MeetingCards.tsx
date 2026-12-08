// One meeting card for every surface (design v3, 3.4 and 3.7): the menu bar window's middle column, the app's
// calendar sidebar, the footer pane and the Today tile. The server decides which card is NOW, NEXT, ENDED or THEN, who is
// late and what the countdown offers; this draws it. The variants differ in how much they show, never in what they say.
import { ChevronDown, Clock, DoorOpen, ExternalLink, Lock, Video } from "lucide-react";
import { createContext, type ReactNode, useContext, useState } from "react";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented";
import { t } from "@/i18n";
import { clock, dateLabel, dayKey } from "@/layout/agendaModel";
import { spanText } from "@/layout/calendarModel";
import { SignInProblem } from "@/layout/SignInProblem";
import { conferenceLink } from "@/lib/conferenceLink";
import { cn } from "@/lib/utils";
import {
  type CardEvent,
  type MeetingCards as Cards,
  cardLabel,
  eventLink,
  groupGuests,
  guestLine,
  httpsOnly,
  joinText,
  type Label,
  type MeetingCard,
  type MeetingState,
  MINUTES,
  openUrl,
  thenLabel,
  useMeetingState,
} from "./meetings";

export type Variant = "window" | "sidebar" | "compact" | "tile";

const MeetingContext = createContext<MeetingState | null>(null);

/** Shares one read, one clock and one set of actions between the cards and the parts beside them. */
export function MeetingProvider({ children }: { children: ReactNode }) {
  return <MeetingContext.Provider value={useMeetingState()}>{children}</MeetingContext.Provider>;
}

export const useMeetingContext = () => useContext(MeetingContext);

export function MeetingCards(props: { variant: Variant; selected?: CardEvent | null; onSelectBack?: () => void }) {
  const shared = useContext(MeetingContext);
  return shared ? <Cards_ {...props} state={shared} /> : <OwnCards {...props} />;
}

function OwnCards(props: { variant: Variant; selected?: CardEvent | null; onSelectBack?: () => void }) {
  return <Cards_ {...props} state={useMeetingState()} />;
}

const bare = (): Cards =>
  // biome-ignore lint/suspicious/noThenProperty: `then` is the answer's own field
  ({ v: 1, now: new Date().toISOString(), first: null, then: null }); // NOSONAR: `then` is the answer's own field

const TONE = { ink: "text-foreground", warn: "text-warn" } as const;

function Cards_({
  variant,
  selected,
  onSelectBack,
  state,
}: {
  variant: Variant;
  selected?: CardEvent | null;
  onSelectBack?: () => void;
  state: MeetingState;
}) {
  const { query, now, offline } = state;
  // A meeting picked from the week can be shown without the answer; nothing else about it needs the server.
  const cards = state.cards ?? (selected ? bare() : undefined);
  if (query.isPending && !selected) return <p className="text-sm text-muted-foreground">{t("calendar.loading")}</p>;
  // Never "Loading" for good: a failed or late answer says why, and the next refresh tries again.
  if (!cards) return <p className="text-sm">{query.error?.message || t("calendar.unavailable")}</p>;
  if (cards.problem)
    return (
      <section
        data-variant={variant}
        className="space-y-2 rounded-xl border border-border bg-card p-3 text-sm"
        aria-label={t("calendar.title")}
      >
        {variant === "window" || variant === "compact" || variant === "tile" ? (
          <>
            <p className="break-words">{cards.problem}</p>
            <p className="text-muted-foreground">{t("calendar.card.problem")}</p>
          </>
        ) : (
          <SignInProblem problem={cards.problem} />
        )}
      </section>
    );
  const chosen: MeetingCard | null = selected
    ? { kind: "next", event: selected, guests: groupGuests(selected), can: [] }
    : cards.first;
  const full = variant === "window" || variant === "sidebar";
  return (
    <div className="space-y-3" data-variant={variant} data-offline={offline || undefined}>
      {chosen ? (
        <FirstCard
          card={chosen}
          cards={cards}
          now={now}
          variant={variant}
          state={state}
          picked={Boolean(selected)}
          onBack={onSelectBack}
        />
      ) : (
        <Block label={{ text: t("calendar.card.nextBare"), tone: "ink" }}>
          <p className="text-[17px] text-foreground">{t("calendar.card.nothing")}</p>
        </Block>
      )}
      {!selected && cards.then && (
        <ThenCard card={cards.then} first={cards.first} cards={cards} now={now} variant={variant} full={full} />
      )}
    </div>
  );
}

/** A label above its card; the label is the card's name for assistive technology. */
function Block({ label, children }: { label: Label; children: ReactNode }) {
  return (
    <section aria-label={label.text} className="space-y-1.5">
      <p className={cn("text-[13px] font-medium tracking-wide uppercase", TONE[label.tone])}>{label.text}</p>
      <div className="min-w-0 space-y-2 rounded-xl border border-border bg-card p-3 text-sm">{children}</div>
    </section>
  );
}

const zoneOf = (cards: Cards) => cards.timezone ?? null;
const timeRange = (event: CardEvent, cards: Cards) =>
  `${clock(event.start, zoneOf(cards))} – ${clock(event.end, zoneOf(cards))}`;

function dayWord(event: CardEvent, now: number, cards: Cards): string {
  const day = dayKey(event.start, zoneOf(cards));
  if (day === dayKey(now, zoneOf(cards))) return t("calendar.today");
  if (day === dayKey(now + 24 * 3_600_000, zoneOf(cards))) return t("calendar.tomorrow");
  return dateLabel(day);
}

const minutesOf = (event: CardEvent) => Math.round((Date.parse(event.end) - Date.parse(event.start)) / 60_000);

/** "Today 14:00 – 15:00 · 1 h" */
function whenLine(event: CardEvent, now: number, cards: Cards): string {
  return `${dayWord(event, now, cards)} ${timeRange(event, cards)} · ${spanText(minutesOf(event))}`;
}

function room(event: CardEvent): string | null {
  const names = (event.rooms ?? []).filter(Boolean);
  return names.length ? names.join(", ") : null;
}

/** The place, left out when empty or when it only repeats the room or the link. */
function place(event: CardEvent): string | null {
  const where = event.location?.trim();
  if (!where) return null;
  if (where === room(event) || (room(event) ?? "").includes(where)) return null;
  if (/^https?:\/\//i.test(where)) return null;
  return where;
}

function FirstCard({
  card,
  cards,
  now,
  variant,
  state,
  picked,
  onBack,
}: {
  card: MeetingCard;
  cards: Cards;
  now: number;
  variant: Variant;
  state: MeetingState;
  picked: boolean;
  onBack?: () => void;
}) {
  const { event } = card;
  const label: Label = picked
    ? {
        text: t("calendar.card.selected", {
          when: `${dateLabel(dayKey(event.start, zoneOf(cards)))} ${clock(event.start, zoneOf(cards))}`,
        }),
        tone: "ink",
      }
    : cardLabel(card, now, cards);
  const compact = variant === "compact" || variant === "tile";
  const { acts, offline } = state;
  const join = conferenceLink(event.conference_url);
  const link = eventLink(card, cards);
  const title = event.title || t("calendar.noTitle");
  const running = card.kind === "now" && !picked;
  const ended = card.kind === "ended" && !picked;
  const may = (act: "late" | "extend" | "ended" | "gonext" | "decline") =>
    !compact && !picked && !offline && acts.canAct && card.can.includes(act);
  const back = cards.then?.relation === "back_to_back" && running;
  return (
    <Block label={label}>
      {picked && onBack && (
        <Button type="button" variant="ghost" size="sm" onClick={onBack} className="-ml-2 pointer-coarse:min-h-11">
          {t("calendar.card.backToNow")}
        </Button>
      )}
      <div className="flex items-start gap-1.5">
        <h3 className={cn("min-w-0 flex-1 font-semibold break-words", running ? "text-[20px]" : "text-[17px]")}>
          {title}
        </h3>
        {event.private && <PrivateMark />}
        {join && !running && !ended && !compact && <JoinLink url={join} className="shrink-0" />}
      </div>
      {ended ? (
        <EndedActions card={card} cards={cards} may={may} acts={acts} />
      ) : (
        <>
          {running ? <NowBody event={event} /> : <PlaceRows event={event} compact={compact} />}
          {join && (variant === "tile" || (running && !compact)) && (
            <JoinLink url={join} block={running} className={cn(running && "w-full")} />
          )}
          {running && may("late") && card.late && (
            <Button
              type="button"
              variant="outline"
              className="w-full pointer-coarse:min-h-11"
              disabled={acts.busy}
              onClick={() => void acts.run("late")}
            >
              {t("calendar.card.tellLate")}
            </Button>
          )}
          <p className="text-sm text-muted-foreground">
            {running ? (
              <>
                {timeRange(event, cards)} {"·"}{" "}
                {t("calendar.card.endsIn", {
                  span: spanText(Math.max(0, Math.ceil((Date.parse(event.end) - now) / 60_000))),
                })}
              </>
            ) : (
              whenLine(event, now, cards)
            )}
          </p>
          {back && <p className="text-sm text-warn">{t("calendar.card.nextStartsAtEnd")}</p>}
        </>
      )}
      <Draft state={state} title={title} />
      <Status state={state} />
      {!compact && <Guests card={card} running={running} />}
      {compact && <CompactGuests card={card} />}
      {!compact && !running && <NotesAndOrganizer event={event} />}
      {!compact && running && <NotesRow event={event} />}
      {!compact && (
        <Foot
          link={link}
          label={cards.web_label}
          join={join}
          canDecline={may("decline")}
          onDecline={() => void acts.run("decline")}
          variant={variant}
        />
      )}
    </Block>
  );
}

function PrivateMark() {
  return (
    <span className="mt-1 inline-flex shrink-0 items-center gap-1 rounded-sm border border-border px-1.5 text-[11px] font-medium text-muted-foreground">
      <Lock className="size-3" aria-hidden="true" />
      {t("calendar.card.private")}
    </span>
  );
}

function JoinLink({ url, block = false, className }: { url: string; block?: boolean; className?: string }) {
  const https = httpsOnly(url) ?? url;
  return (
    <Button
      type="button"
      variant={block ? "solid" : "outline"}
      className={cn(block && "h-10", "pointer-coarse:min-h-11", className)}
      onClick={() => openUrl(https)}
    >
      <Video aria-hidden="true" />
      {joinText(url)}
    </Button>
  );
}

function OpenIn({ url, label }: { url: string; label: string }) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      className="-ml-2 pointer-coarse:min-h-11"
      onClick={() => openUrl(url)}
    >
      <ExternalLink aria-hidden="true" />
      {t("calendar.card.openIn", { label })}
    </Button>
  );
}

/** The running meeting: room first and large, then the place. */
function NowBody({ event }: { event: CardEvent }) {
  const where = room(event);
  const at = place(event);
  return (
    <div className="space-y-0.5 text-[17px]">
      {where && (
        <p className="flex items-start gap-1.5 font-semibold break-words">
          <DoorOpen className="mt-1 size-4 shrink-0" aria-hidden="true" />
          <span className="sr-only">{t("calendar.card.room")}: </span>
          {where}
        </p>
      )}
      {at && (
        <p className={cn("break-words", where && "pl-[22px]")}>
          <span className="sr-only">{t("calendar.card.place")}: </span>
          {at}
        </p>
      )}
    </div>
  );
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex gap-2">
      <dt className="w-20 shrink-0 text-muted-foreground">{term}</dt>
      <dd className="min-w-0 flex-1 break-words">{children}</dd>
    </div>
  );
}

function PlaceRows({ event, compact }: { event: CardEvent; compact: boolean }) {
  const where = room(event);
  const at = place(event);
  if (!where && !at) return null;
  return (
    <dl className={cn("space-y-0.5", compact && "text-[13px]")}>
      {where && <Fact term={t("calendar.card.room")}>{where}</Fact>}
      {at && <Fact term={t("calendar.card.place")}>{at}</Fact>}
    </dl>
  );
}

function EndedActions({
  card,
  cards,
  may,
  acts,
}: {
  card: MeetingCard;
  cards: Cards;
  may: (act: "late" | "extend" | "ended" | "gonext" | "decline") => boolean;
  acts: MeetingState["acts"];
}) {
  const follow = cards.then !== null;
  const buttons: { act: "extend" | "ended" | "gonext"; label: string }[] = [
    { act: "extend", label: t(follow ? "calendar.card.stayLonger" : "calendar.card.extend") },
    follow ? { act: "gonext", label: t("calendar.card.goNext") } : { act: "ended", label: t("calendar.card.done") },
  ];
  const offered = buttons.filter((button) => may(button.act) || (button.act === "ended" && may("ended")));
  void card;
  if (!offered.length) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {offered.map((button) => (
        <Button
          key={button.act}
          type="button"
          variant="outline"
          className="pointer-coarse:min-h-11"
          disabled={acts.busy}
          onClick={() => void acts.run(button.act)}
        >
          {button.label}
        </Button>
      ))}
    </div>
  );
}

/** The message the countdown drafted, shown before anything is sent (a decline or a note to the organizer). */
function Draft({ state, title }: { state: MeetingState; title: string }) {
  const { acts } = state;
  const pending = acts.pending;
  if (!pending?.draft) return null;
  const heading =
    pending.act === "decline"
      ? t("calendar.card.draftDecline", { title })
      : t("calendar.card.draftLate", { to: pending.draft.to || "" });
  return (
    <fieldset aria-label={heading} className="min-w-0 space-y-2 rounded-lg border border-border p-2.5">
      <p className="font-medium break-words">{heading}</p>
      <p className="text-sm whitespace-pre-line break-words text-muted-foreground">{pending.draft.text}</p>
      {pending.act !== "decline" && (
        <SegmentedControl
          legend={t("calendar.card.draftMinutes")}
          value={String(pending.minutes)}
          onSelect={(value) => void acts.rechoose(Number(value) as (typeof MINUTES)[number])}
          segments={MINUTES.map((minutes) => ({ value: String(minutes), label: String(minutes), icon: Clock }))}
        />
      )}
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="solid"
          className="pointer-coarse:min-h-11"
          disabled={acts.busy}
          onClick={() => void acts.approve()}
        >
          {t(pending.act === "decline" ? "calendar.card.draftDeclineSend" : "calendar.card.draftSend")}
        </Button>
        <Button
          type="button"
          variant="outline"
          className="pointer-coarse:min-h-11"
          disabled={acts.busy}
          onClick={acts.dismiss}
        >
          {t("calendar.card.notNow")}
        </Button>
      </div>
    </fieldset>
  );
}
function Status({ state }: { state: MeetingState }) {
  const { acts } = state;
  const text = acts.busy
    ? t("calendar.card.acting")
    : acts.problem === "changed"
      ? t("calendar.card.actChanged")
      : acts.problem === "failed"
        ? t("calendar.card.actFailed")
        : acts.sent
          ? t("calendar.card.actSent")
          : null;
  if (!text) return null;
  return (
    <p role="status" className={cn("text-sm", acts.problem ? "text-warn" : "text-muted-foreground")}>
      {text}
    </p>
  );
}

function namesLine(names: string[]): string {
  return names.length > 8
    ? `${names.slice(0, 8).join(", ")}, ${t("calendar.card.moreGuests", { count: names.length - 8 })}`
    : names.join(", ");
}

/** NOW: one line with Show; NEXT: the groups in place. */
function Guests({ card, running }: { card: MeetingCard; running: boolean }) {
  const [open, setOpen] = useState(!running);
  const g = card.guests;
  const all = g.accepted.length + g.tentative.length + g.pending.length + g.declined.length + g.unknown.length;
  const answer = !running && card.event.response && card.event.response !== "accepted" ? card.event.response : null;
  if (all === 0 && !answer) return null;
  const groups = (
    <dl className="space-y-0.5">
      {g.unknown.length > 0 && (
        <Fact term={t("calendar.card.guests", { count: g.unknown.length })}>{namesLine(g.unknown)}</Fact>
      )}
      {g.accepted.length > 0 && (
        <Fact term={t("calendar.card.accepted", { count: g.accepted.length })}>{namesLine(g.accepted)}</Fact>
      )}
      {g.tentative.length > 0 && (
        <Fact term={t("calendar.card.maybe", { count: g.tentative.length })}>{namesLine(g.tentative)}</Fact>
      )}
      {g.pending.length > 0 && (
        <Fact term={t("calendar.card.noAnswer", { count: g.pending.length })}>{namesLine(g.pending)}</Fact>
      )}
      {g.declined.length > 0 && (
        <Fact term={t("calendar.card.declined")}>
          <span title={g.declined.join(", ")}>{g.declined.length}</span>
          <span className="sr-only">: {g.declined.join(", ")}</span>
        </Fact>
      )}
    </dl>
  );
  return (
    <div className="space-y-1">
      {running && (
        <p className="flex items-center justify-between gap-2 text-sm text-muted-foreground">
          <span className="min-w-0">{guestLine(g)}</span>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-expanded={open}
            className="pointer-coarse:min-h-11"
            onClick={() => setOpen(!open)}
          >
            {t(open ? "calendar.card.hide" : "calendar.card.show")}
          </Button>
        </p>
      )}
      {open && groups}
      {answer && (
        <p className="text-sm text-muted-foreground">
          {t("calendar.card.yourAnswer", { answer: t(`calendar.reply.${answer}`) })}
        </p>
      )}
    </div>
  );
}

function CompactGuests({ card }: { card: MeetingCard }) {
  const line = guestLine(card.guests);
  return line ? <p className="text-[13px] text-muted-foreground">{line}</p> : null;
}

function NotesRow({ event }: { event: CardEvent }) {
  const [open, setOpen] = useState(false);
  if (event.withheld?.includes("description") || (event.private && !event.description))
    return <p className="text-sm text-muted-foreground">{t("calendar.card.notesPrivate")}</p>;
  if (!event.description) return null;
  return (
    <div className="flex items-start gap-2 text-sm">
      <p className={cn("min-w-0 flex-1 whitespace-pre-line break-words", open ? "line-clamp-[12]" : "line-clamp-1")}>
        <span className="text-muted-foreground">{t("calendar.card.notes")} </span>
        {event.description}
      </p>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        aria-expanded={open}
        className="shrink-0 pointer-coarse:min-h-11"
        onClick={() => setOpen(!open)}
      >
        {t(open ? "calendar.card.showLess" : "calendar.card.showMore")}
      </Button>
    </div>
  );
}

function NotesAndOrganizer({ event }: { event: CardEvent }) {
  const [open, setOpen] = useState(false);
  const who = event.organized_by_user ? t("calendar.card.you") : event.organizer?.name || event.organizer?.email;
  const withheld = event.withheld?.includes("description") || (event.private && !event.description);
  return (
    <div className="space-y-1.5">
      {withheld ? (
        <p className="text-sm text-muted-foreground">{t("calendar.card.notesPrivate")}</p>
      ) : (
        event.description && (
          <div className="space-y-0.5 text-sm">
            <p className={cn("whitespace-pre-line break-words", open ? "line-clamp-[12]" : "line-clamp-4")}>
              <span className="text-muted-foreground">{t("calendar.card.notes")} </span>
              {event.description}
            </p>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-expanded={open}
              className="-ml-2 pointer-coarse:min-h-11"
              onClick={() => setOpen(!open)}
            >
              {t(open ? "calendar.card.showLess" : "calendar.card.showMore")}
            </Button>
          </div>
        )
      )}
      {who && (
        <dl>
          <Fact term={t("calendar.organizer")}>{who}</Fact>
        </dl>
      )}
    </div>
  );
}

function Foot({
  link,
  label,
  join,
  canDecline,
  onDecline,
  variant,
}: {
  link: string | null;
  label?: string | null;
  join: string | null;
  canDecline: boolean;
  onDecline: () => void;
  variant: Variant;
}) {
  const [more, setMore] = useState(false);
  const extras = variant === "sidebar" && (canDecline || join);
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {link && label ? <OpenIn url={link} label={label} /> : <span />}
        {extras && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-expanded={more}
            className="pointer-coarse:min-h-11"
            onClick={() => setMore(!more)}
          >
            {t("calendar.card.more")}
            <ChevronDown aria-hidden="true" />
          </Button>
        )}
      </div>
      {more && extras && (
        <div className="flex flex-wrap gap-2">
          {canDecline && (
            <Button type="button" variant="outline" size="sm" className="pointer-coarse:min-h-11" onClick={onDecline}>
              {t("calendar.card.decline")}
            </Button>
          )}
          {join && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="pointer-coarse:min-h-11"
              onClick={() => void navigator.clipboard?.writeText(join)}
            >
              {t("calendar.card.copyJoin")}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

/** The meeting after the first: two lines; a click opens it to the full form, "Show less" folds it. */
function ThenCard({
  card,
  first,
  cards,
  now,
  variant,
  full,
}: {
  card: MeetingCard;
  first: MeetingCard | null;
  cards: Cards;
  now: number;
  variant: Variant;
  full: boolean;
}) {
  const [open, setOpen] = useState(false);
  const { event } = card;
  const label = thenLabel(card, first, now, cards);
  const join = conferenceLink(event.conference_url);
  const link = eventLink(card, cards);
  const where = room(event) ?? place(event);
  const title = event.title || t("calendar.noTitle");
  return (
    <section aria-label={label.text} className="space-y-1.5">
      <p className={cn("text-[13px] font-medium tracking-wide uppercase", TONE[label.tone])}>{label.text}</p>
      <div className="min-w-0 rounded-xl border border-border bg-card p-3 text-sm">
        <div className="flex items-start justify-between gap-2">
          {full ? (
            <Button
              type="button"
              variant="ghost"
              aria-expanded={open}
              aria-label={t(open ? "calendar.card.fold" : "calendar.card.unfold", { title })}
              className="h-auto min-w-0 flex-1 justify-start px-1 py-1 text-left text-[15px] font-semibold whitespace-normal break-words pointer-coarse:min-h-11"
              onClick={() => setOpen(!open)}
            >
              {title}
            </Button>
          ) : (
            <p className="min-w-0 flex-1 text-[15px] font-semibold break-words">{title}</p>
          )}
          {join && !open && variant !== "compact" && <JoinLink url={join} className="shrink-0" />}
        </div>
        {!open && (
          <div className="mt-1 flex items-center justify-between gap-2 text-muted-foreground">
            <p className="min-w-0 break-words">
              {timeRange(event, cards)}
              {where ? ` · ${where}` : ""}
            </p>
            {link && cards.web_label && full && (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                title={t("calendar.card.openIn", { label: cards.web_label })}
                aria-label={t("calendar.card.openIn", { label: cards.web_label })}
                className="shrink-0 pointer-coarse:size-11"
                onClick={() => openUrl(link)}
              >
                <ExternalLink aria-hidden="true" />
              </Button>
            )}
          </div>
        )}
        {open && (
          <div className="mt-2 space-y-2">
            {join && <JoinLink url={join} />}
            <PlaceRows event={event} compact={false} />
            <p className="text-muted-foreground">{whenLine(event, now, cards)}</p>
            <Guests card={card} running={false} />
            <NotesAndOrganizer event={event} />
            <Foot
              link={link}
              label={cards.web_label}
              join={join}
              canDecline={false}
              onDecline={() => undefined}
              variant={variant}
            />
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="-ml-2 pointer-coarse:min-h-11"
              onClick={() => setOpen(false)}
            >
              {t("calendar.card.showLess")}
            </Button>
          </div>
        )}
      </div>
    </section>
  );
}

/** The phone's bar above the home indicator: Join, and the countdown's offers for the first card. */
export function PhoneActionBar({ state }: { state: MeetingState }) {
  const { cards, acts, offline } = state;
  const card = cards?.first;
  if (!cards || !card) return null;
  const join = conferenceLink(card.event.conference_url);
  const may = (act: "late" | "extend" | "ended" | "gonext") => !offline && acts.canAct && card.can.includes(act);
  const follow = cards.then !== null;
  const extras: { act: "late" | "extend" | "ended" | "gonext"; label: string }[] = [
    ...(card.kind === "now" && card.late && may("late")
      ? [{ act: "late" as const, label: t("calendar.card.tellLate") }]
      : []),
    ...(card.kind === "ended" && may("extend")
      ? [{ act: "extend" as const, label: t(follow ? "calendar.card.stayLonger" : "calendar.card.extend") }]
      : []),
    ...(card.kind === "ended" && follow && may("gonext")
      ? [{ act: "gonext" as const, label: t("calendar.card.goNext") }]
      : []),
    ...(card.kind === "ended" && !follow && may("ended")
      ? [{ act: "ended" as const, label: t("calendar.card.done") }]
      : []),
  ];
  if (!join && extras.length === 0) return null;
  return (
    <div
      data-phone-bar=""
      className="flex flex-wrap gap-2 rounded-t-xl border border-b-0 border-border bg-card p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:hidden"
    >
      {join && <JoinLink url={join} block className="min-w-0 flex-1" />}
      {extras.map((extra) => (
        <Button
          key={extra.act}
          type="button"
          variant="outline"
          className="h-10 pointer-coarse:min-h-11"
          disabled={acts.busy}
          onClick={() => void acts.run(extra.act)}
        >
          {extra.label}
        </Button>
      ))}
    </div>
  );
}
