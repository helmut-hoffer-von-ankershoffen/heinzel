// What lies over the talk to get around in it by time: the date on top, which opens the month and the contents, the
// rail at the edge, and the ways back at the bottom. A talk of one section has none of it.
import { ArrowDown, ChevronDown, Undo2 } from "lucide-react";
import {
  type ReactNode,
  type RefObject,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import type { SchemaChatDay } from "@/api/schema";
import { Frame, SHEET } from "@/chat/inside/Frame";
import { AnchoredPopover } from "@/components/AnchoredPopover";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { addDays } from "@/layout/agendaModel";
import { dayHeading, dayOf, useNow } from "@/lib/dayTime";
import { sectionAt } from "./axis";
import { Contents } from "./Contents";
import { FindBar } from "./FindBar";
import { Month, monthOf } from "./Month";
import { Rail } from "./Rail";
import type { ChatTime } from "./useChatTime";
import { useFind } from "./useFind";
import { dayShort } from "./words";

const HOUR = 3_600_000;

type Quick = { words: string; go: () => void };

/** The places in time that people name, as far as something was said there. */
function quickOnes(time: ChatTime, now: Date, today: string): Quick[] {
  const days = time.times?.days ?? [];
  const sections = time.axis.sections;
  const found: Quick[] = [];
  const hour = now.getTime() - HOUR;
  if (sections.some(({ at }) => Date.parse(at) <= hour) && Date.parse(sections.at(-1)?.until ?? "") > hour)
    found.push({
      words: t("chatTime.quick.hour"),
      go: () => time.go({ at: new Date(hour).toISOString() }, { focus: true }),
    });
  const day = (words: string, from: string, to: string) => {
    const first = days.find((one) => one.day >= from && one.day <= to);
    if (first) found.push({ words, go: () => time.go({ place: first.place }, { focus: true }) });
  };
  day(t("oneChat.yesterday"), addDays(today, -1), addDays(today, -1));
  const monday = addDays(today, -((new Date(`${today}T12:00:00Z`).getUTCDay() + 6) % 7));
  day(t("chatTime.quick.week"), addDays(monday, -7), addDays(monday, -1));
  if (days.length > 1) day(t("chatTime.quick.first"), days[0]?.day ?? "", days[0]?.day ?? "");
  return found;
}

function GoBackInTime({ time, sessionId, onDone }: { time: ChatTime; sessionId: string; onDone: () => void }) {
  const { axis, times, zone } = time;
  const now = useNow(zone);
  const today = dayOf(now, zone);
  const here = Math.max(0, time.sectionNow());
  const hereDay = dayOf(axis.sections[here]?.at ?? now, zone);
  const [month, setMonth] = useState(monthOf(hereDay));
  const entries = useMemo(
    () =>
      axis.sections
        .map((section, index) => ({ section, index }))
        // A long row of runs stands in each month it reaches into.
        .filter(
          ({ section }) => monthOf(dayOf(section.at, zone)) <= month && monthOf(dayOf(section.until, zone)) >= month,
        )
        .reverse(),
    [axis, month, zone],
  );
  const go = (to: () => void) => {
    // Closed first: closing gives the focus back to the date, and the message it went to takes it from there.
    onDone();
    requestAnimationFrame(() => {
      time.leave();
      to();
    });
  };
  const toDay = (day: SchemaChatDay) => go(() => time.go({ place: day.place }, { focus: true }));
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2 px-1 pt-1">
        {quickOnes(time, now, today).map(({ words, go: to }) => (
          <Button
            key={words}
            type="button"
            size="sm"
            variant="outline"
            className="min-h-9 rounded-full"
            onClick={() => go(to)}
          >
            {words}
          </Button>
        ))}
      </div>
      <Month month={month} days={times?.days ?? []} today={today} here={hereDay} onMonth={setMonth} onDay={toDay} />
      <h4 className="px-2 text-sm font-medium">{t("chatTime.contents")}</h4>
      <div data-contents="" className="max-h-72 overflow-y-auto overscroll-contain">
        <Contents
          key={month}
          sections={entries}
          sessionId={sessionId}
          now={now}
          zone={zone}
          here={here}
          onGo={(index) => go(() => time.goSection(index, true))}
        />
      </div>
    </div>
  );
}

/** The date over the talk. It says where one reads, and leads anywhere else. */
function DateButton({
  time,
  open,
  onOpen,
  button,
}: {
  time: ChatTime;
  open: boolean;
  onOpen: () => void;
  button: RefObject<HTMLButtonElement | null>;
}) {
  const { axis, spot, zone } = time;
  const now = useNow(zone);
  const at = useSyncExternalStore(spot.subscribe, () => axis.sections[sectionAt(axis, spot.now().place)]?.at);
  if (!at) return null;
  return (
    <button
      ref={button}
      type="button"
      data-chat-date=""
      aria-expanded={open}
      aria-label={t("chatTime.date", { day: dayHeading(at, now, zone) })}
      onClick={onOpen}
      className="pointer-events-auto relative flex h-7 items-center gap-1 rounded-full border border-border bg-popover px-3 text-xs font-medium text-muted-foreground shadow-sm before:absolute before:inset-x-0 before:-inset-y-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {dayShort(at, now, zone)}
      <ChevronDown aria-hidden className="size-3" />
    </button>
  );
}

const ROUND = "pointer-events-auto size-11 rounded-full bg-popover shadow-md";

/** To the newest message, and to where one came from; only while there is somewhere to go. */
function Ways({ time, away }: { time: ChatTime; away: boolean }) {
  const { goBack, spot, toEnd } = time;
  const seen = useSyncExternalStore(spot.subscribe, spot.now);
  return (
    <div className="pointer-events-none absolute right-5 bottom-3 z-10 flex flex-col gap-2 pointer-coarse:right-12">
      {seen.back && (
        <Button
          type="button"
          size="icon"
          variant="outline"
          className={ROUND}
          aria-label={t("chatTime.back")}
          title={t("chatTime.back")}
          onClick={goBack}
        >
          <Undo2 aria-hidden className="size-5" />
        </Button>
      )}
      {(away || !seen.atEnd) && (
        <Button
          type="button"
          size="icon"
          variant="outline"
          className={ROUND}
          aria-label={t("durable.newest")}
          title={t("durable.newest")}
          onClick={toEnd}
        >
          <ArrowDown aria-hidden className="size-5" />
        </Button>
      )}
    </div>
  );
}

export type Search = {
  /** 0 while it is closed; else another number each time it was asked for. */
  open: number;
  /** The newest message, so that what is said meanwhile is found too. */
  newest: string;
  onClose: (place: number | undefined) => void;
  onFound: (place: number) => void;
  onOther: (session: string, place: number) => void;
};

/** Everything over the talk, around the talk itself (`children`). */
export function TimeLayer({
  time,
  sessionId,
  away,
  search,
  children,
}: {
  time: ChatTime;
  sessionId: string;
  /** An older place is shown, which is not the end of the talk. */
  away: boolean;
  search: Search;
  children: ReactNode;
}) {
  const { leave } = time;
  const find = useFind(sessionId, time.zone, search.newest, search.open > 0);
  const { clear, place, step } = find;
  const { onFound } = search;
  /** The place the search showed last: the keyboard goes on there once it is closed. */
  const shown = useRef<number>(undefined);
  const show = useCallback(
    (found: number) => {
      shown.current = found;
      leave();
      onFound(found);
    },
    [leave, onFound],
  );
  // The newest place is shown at once, as a browser's own search does; the way back leads to before the search.
  const first = !find.stale && find.at < 0 && find.places.length > 0;
  useEffect(() => {
    if (first) step(1);
  }, [first, step]);
  useEffect(() => {
    if (place !== undefined) show(place);
  }, [place, show]);
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const close = () => setOpen(false);
  const sheet = typeof window !== "undefined" && window.innerWidth < SHEET;
  const label = t("chatTime.title");
  const panel = <GoBackInTime time={time} sessionId={sessionId} onDone={close} />;
  return (
    <>
      <div className="relative flex min-h-0 flex-1 flex-col">
        {search.open > 0 && (
          <div className="pointer-events-none absolute inset-x-0 top-1 z-20 flex justify-center">
            <FindBar
              find={find}
              zone={time.zone}
              focusAgain={search.open}
              onClose={() => {
                search.onClose(shown.current);
                shown.current = undefined;
                clear();
              }}
              onHit={(hit) => {
                if (hit.session_id !== sessionId) search.onOther(hit.session_id, hit.place);
                else if (find.marked.has(hit.place)) find.setStands(hit.place);
                else show(hit.place);
              }}
            />
          </div>
        )}
        {time.walks && search.open === 0 && (
          <div className="pointer-events-none absolute inset-x-0 top-2 z-10 flex justify-center">
            <DateButton time={time} open={open} onOpen={() => setOpen(!open)} button={button} />
          </div>
        )}
        {children}
        {time.walks && <Rail time={time} marks={search.open > 0 ? find.places : undefined} />}
        <Ways time={time} away={away} />
      </div>
      {open &&
        (sheet ? (
          <Frame form="sheet" fits label={label} opener={button} onClose={close}>
            <div className="min-h-0 overflow-y-auto p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">{panel}</div>
          </Frame>
        ) : (
          <AnchoredPopover anchor={button} onClose={close} role="dialog" aria-label={label} className="w-80">
            {panel}
          </AnchoredPopover>
        ))}
    </>
  );
}
