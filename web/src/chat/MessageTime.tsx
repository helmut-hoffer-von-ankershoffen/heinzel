// Times on demand (canvas boards Options and Timeline note): never a time beside every message. Each message carries
// its `<time>` for screen readers; the same time shows above the message on mouse hover, on keyboard focus or after a
// tap, and Escape hides it again. Under a message of the person's own a whole row shows there instead: how long ago it
// was and what can be done with it (`foot`). The messages are one tab stop (the newest), the arrow keys walk the others, so a
// long conversation never costs hundreds of Tab presses. Day headings ("Today", "Yesterday", "Thursday 13 November")
// say which day a run of messages belongs to; their words come from `lib/dayTime`.
import { type KeyboardEvent, type MouseEvent, type ReactNode, useId, useRef, useState } from "react";
import { ROW_ROOM } from "@/chat/answer/OwnRow";
import { dayHeading, fullMoment, timeOfDay, useNow } from "@/lib/dayTime";
import { cn } from "@/lib/utils";

export function DayHeading({ at, zone }: { at: string; zone?: string }) {
  const now = useNow(zone);
  return (
    <h3 data-day-heading="" className="pt-2 text-center text-xs font-medium text-muted-foreground">
      {dayHeading(at, now, zone)}
    </h3>
  );
}

const ROW = "[data-message-time-row]";

/** Up and Down walk from one message to the next; the rest of the keys are the page's. */
function walk(event: KeyboardEvent<HTMLElement>) {
  // A key pressed in a control inside the message (a link, a button) stays that control's.
  if (event.target !== event.currentTarget) return;
  if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
  if (event.altKey) return; // from section to section (useChatTime)
  const rows = [...(event.currentTarget.closest("[data-message-speaker]")?.parentElement?.querySelectorAll(ROW) ?? [])];
  const next = rows[rows.indexOf(event.currentTarget) + (event.key === "ArrowDown" ? 1 : -1)];
  if (next instanceof HTMLElement) {
    event.preventDefault();
    next.focus();
  }
}

/** The room above a bubble for its time. A message without a time yet has it too, so nothing moves when it gets one. */
export const TIME_ROOM = "pt-4";

export function MessageTime({
  at,
  own,
  tabbable = true,
  zone,
  foot,
  under,
  open = false,
  above,
  children,
}: {
  at?: string | null;
  own: boolean;
  /** The one message the Tab key reaches (the newest); the others are reached with the arrow keys. */
  tabbable?: boolean;
  zone?: string;
  /** The row under a message of the person's, in place of the time above it; told whether it shows. */
  foot?: (shown: boolean) => ReactNode;
  /** What stands between the bubble and that row: how a message on its way stands. */
  under?: ReactNode;
  /** The row shows whatever the pointer does, as while it says something. */
  open?: boolean;
  /** The line of a section that begins here (chat/time/SectionLine): it has the time already. */
  above?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  const [hover, setHover] = useState(false);
  const [focus, setFocus] = useState(false);
  const [tapped, setTapped] = useState(false);
  // A press with a pointer focuses the row too; the tap owns that case, so focus alone only counts for the keyboard.
  const pressed = useRef(false);
  const shown = hover || focus || tapped || open;
  const toggle = (event: MouseEvent<HTMLElement>) => {
    pressed.current = false;
    const target = event.target instanceof Element ? event.target : null;
    const selection = window.getSelection();
    if (target?.closest("a, button, input, summary, textarea") || (selection && !selection.isCollapsed)) return;
    setTapped((value) => !value);
  };
  return (
    <article
      tabIndex={tabbable ? 0 : -1}
      aria-describedby={at ? id : undefined}
      data-message-time-row=""
      className={cn(
        "relative min-h-11 rounded-lg [&:has(>[data-section-line])>[data-message-time]]:hidden focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        own
          ? // The line of a section stands in the space before the message: under it is the room of its row.
            cn("flex flex-col items-end gap-1 [&>[data-section-line]]:-top-4", ROW_ROOM)
          : TIME_ROOM,
      )}
      onPointerEnter={(event) => event.pointerType === "mouse" && setHover(true)}
      onPointerLeave={() => setHover(false)}
      onPointerDown={() => {
        pressed.current = true;
        // The press has focused the row by the time it ends. A press dragged off the row never clicks it, so the end
        // of the press, wherever it is, forgets it: a later keyboard focus shows the time again.
        const release = () => {
          pressed.current = false;
          window.removeEventListener("pointerup", release, true);
          window.removeEventListener("pointercancel", release, true);
        };
        window.addEventListener("pointerup", release, true);
        window.addEventListener("pointercancel", release, true);
      }}
      onFocus={() => setFocus(!pressed.current)}
      onBlur={(event) => {
        // On to a button of the row: it stays there under the hand.
        if (event.currentTarget.contains(event.relatedTarget)) return;
        setFocus(false);
        setTapped(false);
      }}
      onClick={toggle}
      onKeyDown={(event) => {
        if (event.key === "Escape" && shown) {
          setHover(false);
          setTapped(false);
          setFocus(false);
          event.stopPropagation();
          return;
        }
        walk(event);
      }}
    >
      {at && (
        <time id={id} dateTime={at} className="sr-only">
          {fullMoment(at, zone)}
        </time>
      )}
      {above}
      {shown && at && !own && (
        <span
          aria-hidden="true"
          data-message-time=""
          className={cn("pointer-events-none absolute top-0 left-0 h-4 text-xs leading-4 text-muted-foreground")}
        >
          {timeOfDay(at, zone)}
        </span>
      )}
      {own ? <div className="min-w-0 max-w-full">{children}</div> : children}
      {under && <div className="max-w-full space-y-1">{under}</div>}
      {foot?.(shown)}
    </article>
  );
}
