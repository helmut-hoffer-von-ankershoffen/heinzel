// One meeting card for every surface (design v3, 3.4 and 3.7): the menu bar window's middle column, the app's
// calendar sidebar, the footer pane and the Today tile. The server decides which card is NOW, NEXT, ENDED or THEN, who is
// late and what the countdown offers; this draws it. The variants differ in how much they show, never in what they say.
import { DoorOpen, ExternalLink, Lock, Video } from "lucide-react";
import { createContext, type ReactNode, useContext, useState } from "react";
import { AboutLine } from "@/components/AboutNumbers";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { clock, dateLabel, dayKey } from "@/layout/agendaModel";
import { spanText } from "@/layout/calendarModel";
import { isExpiredSignIn, SignInProblem } from "@/layout/SignInProblem";
import { conferenceLink } from "@/lib/conferenceLink";
import { cn } from "@/lib/utils";
import { AsOf } from "./AsOf";
import { AnswerButtons, AnswerMark, LOOK, type Look, lookOf } from "./answer";
import { InvitationsCard } from "./InvitationsCard";
import { MeetingActs, rowOf } from "./MeetingActs";
import {
  afterText,
  type CardEvent,
  type MeetingCards as Cards,
  cardLabel,
  eventLink,
  guestLine,
  httpsOnly,
  joinText,
  type Label,
  type MeetingCard,
  type MeetingState,
  noticeText,
  openUrl,
  savedText,
  thenLabel,
  unreadText,
  useMeetingState,
  weekText,
} from "./meetings";
import { OverlapCard } from "./OverlapCard";

export type Variant = "window" | "sidebar" | "compact" | "tile";

const MeetingContext = createContext<MeetingState | null>(null);

/** Shares one read, one clock and one set of actions between the cards and the parts beside them. */
export function MeetingProvider({ children }: { children: ReactNode }) {
  return <MeetingContext.Provider value={useMeetingState()}>{children}</MeetingContext.Provider>;
}

export const useMeetingContext = () => useContext(MeetingContext);

export function MeetingCards(props: Readonly<{ variant: Variant }>) {
  const shared = useContext(MeetingContext);
  return shared ? <Cards_ {...props} state={shared} /> : <OwnCards {...props} />;
}

function OwnCards(props: Readonly<{ variant: Variant }>) {
  return <Cards_ {...props} state={useMeetingState()} />;
}

const TONE = { ink: "text-foreground", warn: "text-warn" } as const;

export function MeetingCardsLoading() {
  return <p className="text-sm text-muted-foreground">{t("calendar.loading")}</p>;
}

function Cards_({ variant, state }: { variant: Variant; state: MeetingState }) {
  const { query, now, offline } = state;
  const cards = state.cards;
  if (query.isPending) return <MeetingCardsLoading />;
  // Never "Loading" for good: a failed or late answer says why, and the next refresh tries again.
  if (!cards) return <p className="text-sm">{query.error?.message || t("calendar.unavailable")}</p>;
  if (cards.problem)
    return (
      <section
        data-variant={variant}
        className="space-y-2 rounded-xl border border-border bg-card p-3 text-sm"
        aria-label={t("calendar.title")}
      >
        {variant !== "sidebar" && !isExpiredSignIn(cards.problem) ? (
          <>
            <p className="break-words">{cards.problem}</p>
            {unreadText(cards) && <p>{unreadText(cards)}</p>}
            <p className="text-muted-foreground">{t("calendar.card.problem")}</p>
          </>
        ) : (
          <SignInProblem problem={cards.problem} />
        )}
      </section>
    );
  const chosen = cards.first;
  const unread = unreadText(cards);
  const full = variant === "window" || variant === "sidebar";
  // While hz asks which one, the question names them all: no card of one of them beside it.
  const inQuestion = (card: MeetingCard | null) =>
    card !== null &&
    Boolean(cards.overlap?.ask) &&
    (cards.overlap?.options ?? []).some(
      (option) => option.title === card.event.title && option.start === Date.parse(card.event.start) / 1000,
    );
  return (
    <div className="space-y-3" data-variant={variant} data-offline={offline || undefined}>
      {/* The calendar sidebar says it once, for its cards and its days. */}
      {variant !== "sidebar" && <AsOf since={state.since} zone={zoneOf(cards)} />}
      <Said cards={cards} />
      {cards.overlap && <OverlapCard overlap={cards.overlap} state={state} small={!full} />}
      {/* Before the next one, or after the meeting that runs: where it falls in the day. */}
      {cards.asked && chosen?.kind !== "now" && (
        <FirstCard card={cards.asked} cards={cards} now={now} variant={variant} state={state} />
      )}
      {chosen && chosen.kind === "next" && inQuestion(chosen) ? null : chosen ? (
        <FirstCard card={chosen} cards={cards} now={now} variant={variant} state={state} />
      ) : cards.asked ? null : (
        <Block label={{ text: t("calendar.card.nextBare"), tone: "ink" }}>
          {unread ? (
            <p className="text-muted-foreground">{unread}</p>
          ) : (
            <p className="text-[17px] text-foreground">{t("calendar.card.nothing")}</p>
          )}
        </Block>
      )}
      {cards.asked && chosen?.kind === "now" && (
        <FirstCard card={cards.asked} cards={cards} now={now} variant={variant} state={state} />
      )}
      {cards.then && !inQuestion(cards.then) && (
        <ThenCard
          card={cards.then}
          first={cards.first}
          cards={cards}
          now={now}
          variant={variant}
          full={full}
          state={state}
        />
      )}
      {/* Under what is shown too: a meeting in the calendar that can't be read is not among these cards. */}
      {unread && (chosen || cards.asked) && <p className="text-sm text-muted-foreground">{unread}</p>}
      {full && <InvitationsCard cards={cards} act={!offline} />}
      {full && cards.week && (
        <AboutLine about={cards.week.about}>
          <p className="text-xs text-muted-foreground">{weekText(cards.week)}</p>
        </AboutLine>
      )}
    </div>
  );
}

/** What just happened, once: a meeting moved or was cancelled, minutes given back; in the morning a day without a break. */
function Said({ cards }: { cards: Cards }) {
  const zone = zoneOf(cards);
  const run = cards.long_run;
  const lines = [
    cards.notice ? noticeText(cards.notice, zone) : null,
    cards.saved ? savedText(cards.saved) : null,
    cards.countdown?.followed ?? null,
    run
      ? t("calendar.card.longRun", {
          start: clock(run.start * 1000, zone),
          end: clock(run.end * 1000, zone),
          title: run.title,
        })
      : null,
  ].filter((line): line is string => line !== null);
  if (lines.length === 0) return null;
  return (
    <div role="status" className="space-y-0.5 text-sm">
      {lines.map((line) => (
        <p key={line} className="whitespace-pre-line break-words">
          {line}
        </p>
      ))}
    </div>
  );
}

/** Under the running meeting: when to leave it, or what comes when it ends; then how long it goes on without a break. */
function Following({ cards }: { cards: Cards }) {
  const zone = zoneOf(cards);
  const { countdown } = cards;
  if (!countdown) return null;
  const leaves = countdown.runs_until && cards.countdown_target ? cards.countdown_target : null;
  const chain = countdown.then;
  return (
    <>
      {leaves && cards.then && (
        <p className="text-sm text-warn">
          {t("calendar.card.leaveAt", { time: clock(leaves * 1000, zone), title: cards.then.event.title })}
        </p>
      )}
      {countdown.after && <p className="text-sm text-muted-foreground">{afterText(countdown.after, zone)}</p>}
      {chain && (
        <p className="text-sm text-muted-foreground">
          {t(chain.more === 1 ? "calendar.card.chainOne" : "calendar.card.chain", {
            count: chain.more,
            time: clock(chain.until * 1000, zone),
          })}
        </p>
      )}
    </>
  );
}

/** A label above its card; the label is the card's name for assistive technology. */
function Block({ label, look = "settled", children }: { label: Label; look?: Look; children: ReactNode }) {
  return (
    <section aria-label={label.text} className="space-y-1.5">
      <p className={cn("text-[13px] font-medium tracking-wide uppercase", TONE[label.tone])}>{label.text}</p>
      <div
        data-look={look}
        className={cn(
          "min-w-0 space-y-2 rounded-xl p-3 text-sm",
          look === "settled" ? "border border-border bg-card" : LOOK[look],
        )}
      >
        {children}
      </div>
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
}: {
  card: MeetingCard;
  cards: Cards;
  now: number;
  variant: Variant;
  state: MeetingState;
}) {
  const { event } = card;
  const label: Label = cardLabel(card, now, cards);
  const compact = variant === "compact" || variant === "tile";
  const row = rowOf(card, state);
  // Not from old cards: the meeting may have moved, or its link changed.
  const join = state.offline ? null : conferenceLink(event.conference_url);
  // The countdown's row brings its own Join; without one (no countdown, or a running meeting) the link stands alone.
  const plainJoin = join && card.kind !== "ended" && !row.some((choice) => choice.act === "join") ? join : null;
  const link = eventLink(card, cards);
  const title = event.title || t("calendar.noTitle");
  const running = card.kind === "now";
  const ended = card.kind === "ended";
  const back = cards.then?.relation === "back_to_back" && running;
  return (
    <Block label={label} look={lookOf(event)}>
      <div className="flex items-start gap-1.5">
        <h3 className={cn("min-w-0 flex-1 font-semibold break-words", running ? "text-[20px]" : "text-[17px]")}>
          {title}
        </h3>
        {event.private && <PrivateMark />}
        {plainJoin && !compact && <JoinLink url={plainJoin} className="shrink-0" />}
      </div>
      {/* The label of an open one says it; one I said maybe to that runs or just ended has it here. */}
      {(running || ended) && <AnswerMark look={lookOf(event)} />}
      {!ended && (
        <>
          {running ? <NowBody card={card} /> : <PlaceRows card={card} compact={compact} />}
          {plainJoin && variant === "tile" && <JoinLink url={plainJoin} />}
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
          {running && <Following cards={cards} />}
          {back && <p className="text-sm text-warn">{t("calendar.card.nextStartsAtEnd")}</p>}
        </>
      )}
      <MeetingActs
        card={card}
        state={state}
        small={compact}
        barred={variant === "sidebar" && barCard(state) === card}
      />
      {card.kind === "asked" && !row.length && cards.answerable && !state.offline && (
        <AnswerButtons event={event} zone={cards.timezone ?? null} />
      )}
      {!compact && <Guests card={card} running={running} />}
      {compact && <CompactGuests card={card} />}
      {!compact && !running && <NotesAndOrganizer event={event} />}
      {!compact && running && <NotesRow event={event} />}
      {!compact && <Foot link={link} label={cards.web_label} join={join} variant={variant} />}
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

export function JoinLink({
  url,
  block = false,
  title,
  className,
}: {
  url: string;
  block?: boolean;
  /** Which meeting, where the button stands away from its card. */
  title?: string;
  className?: string;
}) {
  const https = httpsOnly(url) ?? url;
  return (
    <Button
      type="button"
      variant={block ? "solid" : "outline"}
      className={cn(block && "h-10", "pointer-coarse:min-h-11", className)}
      title={joinText(url)}
      onClick={() => openUrl(https)}
    >
      <Video aria-hidden="true" />
      {title ? <span className="truncate">{t("calendar.card.joinTitle", { title })}</span> : t("calendar.act.join")}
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

/** The place as hz's one short line, the calendar's full text as its tooltip. */
function PlaceLine({ card, full }: { card: MeetingCard; full: string }) {
  return <span title={full}>{card.where ?? full}</span>;
}

/** The running meeting: room first and large, then the place. */
function NowBody({ card }: { card: MeetingCard }) {
  const { event } = card;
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
          <PlaceLine card={card} full={at} />
        </p>
      )}
    </div>
  );
}

/** One column for every label of the card, as wide as the longest ("No answer yet (12)"). */
function Fact({ term, short = false, children }: { term: string; short?: boolean; children: ReactNode }) {
  return (
    <div className="flex gap-2">
      <dt className={cn("shrink-0 whitespace-nowrap text-muted-foreground", short ? "w-14" : "w-32")}>{term}</dt>
      <dd className="min-w-0 flex-1 break-words">{children}</dd>
    </div>
  );
}

function PlaceRows({ card, compact }: { card: MeetingCard; compact: boolean }) {
  const { event } = card;
  const where = room(event);
  const at = place(event);
  if (!where && !at) return null;
  return (
    <dl className={cn("space-y-0.5", compact && "text-[13px]")}>
      {where && (
        <Fact short={compact} term={t("calendar.card.room")}>
          {where}
        </Fact>
      )}
      {at && (
        <Fact short={compact} term={t("calendar.card.place")}>
          <PlaceLine card={card} full={at} />
        </Fact>
      )}
    </dl>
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
  // The card of a meeting you have not settled says so in its label already.
  const said = card.kind === "asked" || running;
  const answer = !said && card.event.response && card.event.response !== "accepted" ? card.event.response : null;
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
  variant,
}: {
  link: string | null;
  label?: string | null;
  join: string | null;
  variant: Variant;
}) {
  if (!link && !(variant === "sidebar" && join)) return null;
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      {link && label ? <OpenIn url={link} label={label} /> : <span />}
      {variant === "sidebar" && join && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="pointer-coarse:min-h-11"
          onClick={() => void navigator.clipboard?.writeText(join)}
        >
          {t("calendar.card.copyJoin")}
        </Button>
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
  state,
}: {
  state: MeetingState;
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
  const row = rowOf(card, state);
  const conference = state.offline ? null : conferenceLink(event.conference_url);
  const join = row.length ? null : conference;
  const link = eventLink(card, cards);
  const at = place(event);
  const where = room(event) ?? (at ? (card.where ?? at) : null);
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
              className="h-auto min-w-0 flex-1 justify-start px-0 py-1 text-left text-[15px] font-semibold whitespace-normal break-words pointer-coarse:min-h-11"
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
            <p className="min-w-0 break-words" title={at ?? undefined}>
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
        {row.length > 0 && (
          <div className="mt-2 space-y-2">
            <MeetingActs
              card={card}
              state={state}
              small={variant === "compact" || variant === "tile"}
              barred={variant === "sidebar" && barCard(state) === card}
            />
          </div>
        )}
        {open && (
          <div className="mt-2 space-y-2">
            {join && <JoinLink url={join} />}
            <PlaceRows card={card} compact={false} />
            <p className="text-muted-foreground">{whenLine(event, now, cards)}</p>
            <Guests card={card} running={false} />
            <NotesAndOrganizer event={event} />
            <Foot link={link} label={cards.web_label} join={conference} variant={variant} />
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

/** The card whose row the phone's bar shows: the one with the filled button. */
const barCard = ({ cards, ...state }: MeetingState) =>
  [cards?.asked, cards?.first, cards?.then].find(
    (item) => item && rowOf(item, { ...state, cards }).some((choice) => choice.primary),
  ) ?? null;

/** The phone's bar above the home indicator: the row of the card that has the filled button, else the first's Join. */
export function PhoneActionBar({ state }: { state: MeetingState }) {
  const { cards } = state;
  const card = barCard(state);
  const join = state.offline ? null : conferenceLink(cards?.first?.event.conference_url);
  if (!card && !join) return null;
  return (
    <div
      data-phone-bar=""
      className="flex flex-wrap gap-2 rounded-t-xl border border-b-0 border-border bg-card p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:hidden"
    >
      {card ? (
        <MeetingActs card={card} state={state} bar />
      ) : (
        join && <JoinLink url={join} block title={cards?.first?.event.title || undefined} className="min-w-0 flex-1" />
      )}
    </div>
  );
}
