// One event's details, as a sheet over the calendar column (the app's sidebar and the Mac menu bar window): the time
// span with its zone, place and rooms, Join, the organizer, every guest grouped by answer, the agenda with safe links,
// the kind and private marks, what the calendar did not share, and "Open in <Calendar>". Escape or Close shuts it and
// gives the focus back to the row that opened it (`useEventDetail`).
import { ExternalLink, Lock, Video, X } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useCallback, useEffect, useId, useRef, useState } from "react";
import { PaneAction } from "@/components/PaneActions";
import { Prose } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { conferenceLink } from "@/lib/conferenceLink";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";
import { AsOf } from "./AsOf";
import { AnswerButtons, AnswerMark, lookOf } from "./answer";
import {
  type Field,
  type GuestGroup,
  guestCount,
  guestGroups,
  notesMarkdown,
  timeSpan,
  withheldFields,
  zoneName,
} from "./eventDetailModel";
import { type CardEvent, httpsOnly, joinText, openUrl } from "./meetings";

/**
 * The open event and the element to give the focus back to when it closes. `shown`: the calendar it came from is still
 * there to see; once a sign-in is refused the event goes with it, and never comes back from here.
 */
export function useEventDetail<E extends CardEvent>(shown = true) {
  const [held, setEvent] = useState<E | null>(null);
  const event = shown ? held : null;
  useEffect(() => {
    if (!shown) setEvent(null);
  }, [shown]);
  const opener = useRef<HTMLElement | null>(null);
  // The row that opened it when it says so: WebKit does not focus a clicked button, so the focused element is the body.
  const open = useCallback((next: E, row?: HTMLElement) => {
    opener.current = row ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    setEvent(next);
  }, []);
  const close = useCallback(() => {
    setEvent(null);
    const back = opener.current;
    opener.current = null;
    // After the sheet is gone, and only while nobody has the focus: `usePaneFocus` may have given it back already, and
    // the person may be on the next row. A row that left the list (another week) has nothing to take it.
    if (back)
      requestAnimationFrame(() => {
        if (back.isConnected && document.activeElement === document.body) back.focus();
      });
  }, []);
  /** The same event with what just changed, while it is open. */
  const replace = useCallback(
    (next: CardEvent) => setEvent((held) => (held && held.id === next.id ? { ...held, ...next } : held)),
    [],
  );
  return { event, open, close, replace };
}

const FOCUSABLE = 'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function EventDetail({
  event,
  zone,
  webLabel,
  onClose,
  inline = false,
  answerable = false,
  since = null,
  onAnswered,
}: Readonly<{
  /** Since when the calendar it was read from is not fresh; then it is only read, not joined or answered. */
  since?: number | null;
  /** Whether an invitation can be answered here (the calendar takes writes). */
  answerable?: boolean;
  onAnswered?: (event: CardEvent) => void;
  event: CardEvent;
  /** The calendar's time zone; the browser's when the read names none. */
  zone: string | null;
  /** The calendar's name for "Open in <label>". */
  webLabel?: string | null;
  onClose: () => void;
  /** In the flow of the page (the Mac menu bar window, whose height follows its content), not over the column. */
  inline?: boolean;
}>) {
  const titleId = useId();
  const sheet = useRef<HTMLDivElement>(null);
  useEffect(() => {
    sheet.current?.querySelector<HTMLElement>("[data-detail-close]")?.focus();
  }, []);
  // Escape closes this alone: neither the panel nor the menu bar window under it.
  usePaneFocus({ open: true, pane: sheet, onClose, into: "none" });
  // Focus stays in the sheet: Tab from the last control goes to the first and back.
  const onKeyDown = (key: KeyboardEvent<HTMLDivElement>) => {
    if (inline || key.key.toLowerCase() !== "tab" || !sheet.current) return;
    const items = [...sheet.current.querySelectorAll<HTMLElement>(FOCUSABLE)];
    const first = items[0];
    const last = items.at(-1);
    if (!first || !last) return;
    if (key.shiftKey && document.activeElement === first) {
      key.preventDefault();
      last.focus();
    } else if (!key.shiftKey && document.activeElement === last) {
      key.preventDefault();
      first.focus();
    }
  };
  const withheld = withheldFields(event);
  const hidden = (field: Field) => withheld.includes(field);
  const title = event.title || t("calendar.noTitle");
  const join = hidden("conference") || since !== null ? null : conferenceLink(event.conference_url);
  const link = httpsOnly(event.url);
  const rooms = hidden("rooms") ? [] : (event.rooms ?? []).filter(Boolean);
  const location = hidden("location") ? null : event.location?.trim() || null;
  const organizer = event.organized_by_user
    ? t("calendar.card.you")
    : event.organizer?.name?.trim() || event.organizer?.email?.trim() || null;
  const groups = hidden("attendees") ? [] : guestGroups(event);
  const kind = event.kind && event.kind !== "default" ? kindLabel(event.kind) : null;
  const span = timeSpan(event, zone);
  const answering = answerable && since === null && Boolean(event.response) && !event.organized_by_user;
  return (
    <div
      ref={sheet}
      role="dialog"
      aria-modal={inline ? undefined : true}
      aria-labelledby={titleId}
      data-event-detail=""
      onKeyDown={onKeyDown}
      className={cn(
        "flex flex-col bg-background text-foreground",
        inline ? "rounded-xl border border-border" : "absolute inset-0 z-30",
      )}
    >
      <header className="flex items-start gap-2 border-b border-border p-3">
        <div className="min-w-0 flex-1">
          <h2 id={titleId} className="text-[17px] font-semibold break-words">
            {title}
          </h2>
          {(kind || event.private || lookOf(event) !== "settled") && (
            <p className="mt-1 flex flex-wrap items-center gap-1.5">
              <AnswerMark look={lookOf(event)} />
              {kind && <Mark>{kind}</Mark>}
              {event.private && (
                <Mark>
                  <Lock className="size-3" aria-hidden="true" />
                  {t("calendar.detail.private")}
                </Mark>
              )}
            </p>
          )}
        </div>
        <span data-pane-chrome="" className="shrink-0">
          <PaneAction ghost icon={X} onClick={onClose} data-detail-close="">
            {t("calendar.detail.close")}
          </PaneAction>
        </span>
      </header>
      <div className={cn("space-y-4 p-3 text-sm", !inline && "min-h-0 flex-1 overflow-y-auto")}>
        <dl className="space-y-1.5">
          <Row term={t("calendar.detail.when")}>
            <span className="block">{event.all_day ? t("calendar.detail.allDay", { span }) : span}</span>
            <span className="block text-muted-foreground">{t("calendar.detail.zone", { zone: zoneName(zone) })}</span>
          </Row>
          {location && <Row term={t("calendar.detail.location")}>{location}</Row>}
          {rooms.length > 0 && <Row term={t("calendar.detail.rooms")}>{rooms.join(", ")}</Row>}
          {organizer && <Row term={t("calendar.detail.organizer")}>{organizer}</Row>}
          {event.response && !answering && (
            <Row term={t("calendar.detail.yourAnswer")}>{t(`calendar.reply.${event.response}`)}</Row>
          )}
          {kind && <Row term={t("calendar.detail.kind")}>{kind}</Row>}
          {withheld.map((field) => (
            <Row key={field} term={t(`calendar.detail.field.${field}`)}>
              <span className="text-muted-foreground" data-withheld={field}>
                {t("calendar.detail.notShared")}
              </span>
            </Row>
          ))}
        </dl>
        <AsOf since={since} zone={zone} />
        {answering && <AnswerButtons event={event} onAnswered={onAnswered} zone={zone} />}
        {join && (
          <Button
            type="button"
            variant={event.response === "pending" ? "outline" : "solid"}
            className="w-full pointer-coarse:min-h-11"
            onClick={() => openUrl(join)}
          >
            <Video aria-hidden="true" />
            {joinText(join)}
          </Button>
        )}
        {groups.length > 0 && <Guests groups={groups} />}
        {!hidden("description") && event.description && <Notes notes={event.description} />}
        {link && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="-ml-2 pointer-coarse:min-h-11"
            onClick={() => openUrl(link)}
          >
            <ExternalLink aria-hidden="true" />
            {webLabel ? t("calendar.card.openIn", { label: webLabel }) : t("calendar.openInCalendar")}
          </Button>
        )}
      </div>
    </div>
  );
}

function kindLabel(kind: NonNullable<CardEvent["kind"]>): string {
  return kind === "from_gmail"
    ? t("calendar.detail.kind.from_gmail")
    : t(`calendar.kind.${kind}` as "calendar.kind.task");
}

function Mark({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <span className="inline-flex items-center gap-1 rounded-sm border border-border px-1.5 text-[11px] font-medium text-muted-foreground">
      {children}
    </span>
  );
}

function Row({ term, children }: Readonly<{ term: string; children: ReactNode }>) {
  return (
    <div className="flex gap-2">
      <dt className="w-24 shrink-0 text-muted-foreground">{term}</dt>
      <dd className="min-w-0 flex-1 break-words">{children}</dd>
    </div>
  );
}

/** Every guest, by answer, each group with its count; optional guests and the organizer are marked. */
export function Guests({ groups }: Readonly<{ groups: GuestGroup[] }>) {
  return (
    <section aria-label={t("calendar.detail.guests", { count: guestCount(groups) })} className="space-y-2">
      <h3 className="text-[13px] font-medium tracking-wide text-muted-foreground uppercase">
        {t("calendar.detail.guests", { count: guestCount(groups) })}
      </h3>
      {groups.map((group) => (
        <div key={group.answer} data-answer={group.answer}>
          <h4 className="font-medium">{t(`calendar.detail.group.${group.answer}`, { count: group.guests.length })}</h4>
          <ul className="mt-0.5 space-y-0.5">
            {group.guests.map((guest) => (
              <li key={`${guest.label}|${guest.email ?? ""}`} className="break-words">
                {guest.label}
                {guest.email && <span className="text-muted-foreground"> {guest.email}</span>}
                {guest.organizer && (
                  <span className="text-muted-foreground"> · {t("calendar.detail.isOrganizer")}</span>
                )}
                {guest.optional && <span className="text-muted-foreground"> · {t("calendar.detail.optional")}</span>}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}

/** The agenda as plain text in the app's prose: line breaks kept, https links clickable, any markup shown as the
 *  characters it is (the notes are escaped, and the prose renders no HTML). */
export function Notes({ notes }: Readonly<{ notes: string }>) {
  return (
    <section aria-label={t("calendar.detail.notes")} className="space-y-1">
      <h3 className="text-[13px] font-medium tracking-wide text-muted-foreground uppercase">
        {t("calendar.detail.notes")}
      </h3>
      <Prose className="text-sm">{notesMarkdown(notes)}</Prose>
    </section>
  );
}
