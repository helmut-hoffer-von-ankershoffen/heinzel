// The time rail at the right edge of the talk (ADR 0234): how much was said when, as far back as the talk goes. With a
// mouse it is always there, in the room the messages leave free; for a finger it is a grip that comes while one scrolls
// and lets go of the edge again. To the keyboard and to a screen reader both are one slider.
import { ChevronsUpDown } from "lucide-react";
import {
  type KeyboardEvent,
  type PointerEvent,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { t } from "@/i18n";
import { timeOfDay, useNow } from "@/lib/dayTime";
import { cn } from "@/lib/utils";
import { bars, placeAt, scale, sectionAt, yOf } from "./axis";
import type { ChatTime } from "./useChatTime";
import { dayShort, nameOf, placeWords } from "./words";

/** How long the finger rests until a part that is not loaded is read. */
export const RESTS_MS = 120;
/** A press that moves less is a press. */
const STILL = 3;
const WIDE = 10;
/** The most marks of a search that are drawn; more of them would be a solid line. */
const MARKS = 300;

type Look = { y: number; index: number; place: number };

const NONE: readonly number[] = [];

export function Rail({ time, marks = NONE }: { time: ChatTime; marks?: readonly number[] }) {
  const { axis, follow, go, goSection, isLoaded, leave, measure, spot, step, toEnd, zone } = time;
  const now = useNow(zone);
  const seen = useSyncExternalStore(spot.subscribe, spot.now);
  const rail = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState(0);
  useLayoutEffect(() => {
    const box = rail.current;
    if (!box) return;
    const measured = () => setHeight(box.clientHeight);
    measured();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measured);
    observer.observe(box);
    return () => observer.disconnect();
  }, []);
  const path = useMemo(() => bars(axis, height, WIDE), [axis, height]);
  const names = useMemo(() => scale(axis, height, zone), [axis, height, zone]);
  const found = useMemo(() => {
    const lines = new Set(marks.map((place) => Math.round(yOf(axis, place) * height)));
    return [...lines].slice(0, MARKS);
  }, [axis, height, marks]);

  /** Where the mouse or the finger is; null while neither looks for a place. */
  const [look, setLook] = useState<Look | null>(null);
  const drag = useRef<{ from: number; grab: number; moved: boolean; last: number; was: number; grip: boolean } | null>(
    null,
  );
  const [drags, setDrags] = useState(false);
  const rest = useRef<number | undefined>(undefined);
  const wanted = useRef<number | null>(null);
  useEffect(() => () => window.clearTimeout(rest.current), []);

  const here = yOf(axis, seen.place);
  const share = (event: PointerEvent, grab = 0) => {
    const box = rail.current?.getBoundingClientRect();
    return box?.height ? Math.min(1, Math.max(0, (event.clientY - grab - box.top) / box.height)) : 0;
  };
  const lookAt = (y: number): Look => {
    const next = { y, ...placeAt(axis, y) };
    setLook(next);
    return next;
  };

  const press = (event: PointerEvent<HTMLElement>, grip = false) => {
    if (event.button !== 0) return;
    const box = rail.current?.getBoundingClientRect();
    if (!box) return;
    event.preventDefault();
    event.stopPropagation();
    rail.current?.setPointerCapture(event.pointerId);
    measure();
    const grab = grip ? event.clientY - box.top - here * box.height : 0;
    drag.current = { from: event.clientY, grab, moved: false, last: event.clientY, was: seen.place, grip };
    lookAt(share(event, grab));
  };
  const move = (event: PointerEvent<HTMLElement>) => {
    const held = drag.current;
    if (!held) {
      if (event.pointerType === "mouse") lookAt(share(event));
      return;
    }
    if (!held.moved) {
      if (Math.abs(event.clientY - held.from) < STILL) return;
      held.moved = true;
      leave();
      setDrags(true);
    }
    const towards = event.clientY < held.last ? -1 : 1;
    held.last = event.clientY;
    const { place } = lookAt(share(event, held.grab));
    window.clearTimeout(rest.current);
    if (follow(place, towards)) {
      wanted.current = null;
      return;
    }
    // Not loaded: the label is there already, the talk comes when the finger rests.
    wanted.current = Math.round(place);
    rest.current = window.setTimeout(() => arrive(), RESTS_MS);
  };
  const arrive = () => {
    window.clearTimeout(rest.current);
    if (wanted.current !== null) go({ place: wanted.current });
    wanted.current = null;
  };
  const release = () => {
    const held = drag.current;
    drag.current = null;
    setDrags(false);
    if (!held) return;
    if (!held.moved) {
      if (look && !held.grip) goSection(look.index);
    } else if (look && look.y > 0.995) toEnd();
    else arrive();
    setLook(null);
  };
  const cancel = () => {
    const held = drag.current;
    drag.current = null;
    window.clearTimeout(rest.current);
    wanted.current = null;
    setDrags(false);
    setLook(null);
    if (held?.moved) go({ place: held.was });
  };

  const keys = (event: KeyboardEvent<HTMLElement>) => {
    if (event.altKey || event.metaKey || event.ctrlKey) return;
    if (event.key === "Escape" && drag.current) cancel();
    else if (event.key === "ArrowUp" || event.key === "ArrowLeft") step(-1);
    else if (event.key === "ArrowDown" || event.key === "ArrowRight") step(1);
    else if (event.key === "PageUp") step(-1, true);
    else if (event.key === "PageDown") step(1, true);
    else if (event.key === "Home") goSection(0);
    else if (event.key === "End") toEnd();
    else return;
    event.preventDefault();
    event.stopPropagation();
  };
  // The focus may be anywhere while a finger drags.
  useEffect(() => {
    if (!drags) return;
    const escaped = (event: globalThis.KeyboardEvent) => event.key === "Escape" && cancel();
    window.addEventListener("keydown", escaped, true);
    return () => window.removeEventListener("keydown", escaped, true);
  });

  const index = Math.max(0, sectionAt(axis, seen.place));
  const section = axis.sections[index];
  const shown = look ? axis.sections[look.index] : undefined;
  const loads = look !== null && drags && !isLoaded(look.place);
  return (
    <div
      ref={rail}
      role="slider"
      tabIndex={0}
      data-time-rail=""
      data-focus-ring="parent" // it draws its own, and none while a finger drags
      data-drags={drags ? "" : undefined}
      aria-label={t("chatTime.rail")}
      aria-orientation="vertical"
      aria-valuemin={0}
      aria-valuemax={axis.sections.length - 1}
      aria-valuenow={index}
      aria-valuetext={section ? placeWords(section, now, zone) : undefined}
      onKeyDown={keys}
      onPointerDown={press}
      onPointerMove={move}
      onPointerUp={release}
      onPointerCancel={cancel}
      onPointerLeave={() => !drag.current && setLook(null)}
      className={cn(
        "group/rail absolute top-2 right-0 bottom-2 z-10 w-3 touch-none select-none rounded-l outline-none",
        "focus-visible:not-data-drags:ring-2 focus-visible:not-data-drags:ring-ring",
        // A finger reaches the grip alone: everything beside it scrolls the talk.
        "pointer-coarse:pointer-events-none pointer-fine:hover:w-7 pointer-fine:data-drags:w-7",
      )}
    >
      <svg
        aria-hidden="true"
        width={WIDE}
        height={height}
        className={cn(
          "absolute top-0 right-px origin-right fill-muted-foreground/45 transition-[transform,opacity] duration-150",
          "group-hover/rail:scale-x-200 group-focus-visible/rail:scale-x-200 group-data-drags/rail:scale-x-200",
          "pointer-coarse:opacity-0 pointer-coarse:group-focus-visible/rail:opacity-100 pointer-coarse:group-data-drags/rail:opacity-100",
        )}
      >
        <path d={path} />
      </svg>
      {found.map((y) => (
        <span
          key={y}
          aria-hidden="true"
          data-time-mark=""
          style={{ transform: `translateY(${y - 1}px)` }}
          className="absolute top-0 right-px h-[3px] w-2.5 rounded-full bg-primary"
        />
      ))}
      <span
        aria-hidden="true"
        data-time-here=""
        style={{ transform: `translateY(${(look && drags ? look.y : here) * height - 1.5}px)` }}
        className="absolute top-0 right-0 h-[3px] w-3 rounded-full bg-foreground pointer-coarse:opacity-0"
      />
      {/* Only while somebody looks for a place: the talk has the whole width otherwise. */}
      {look &&
        names.map(({ y, words }) => (
          <span
            key={words}
            aria-hidden="true"
            style={{ transform: `translateY(${y}px)` }}
            className="pointer-events-none absolute top-0 right-7 rounded bg-background/90 px-1 text-[0.6875rem] leading-4 whitespace-nowrap text-muted-foreground"
          >
            {words}
          </span>
        ))}
      {look && shown && (
        <span
          aria-hidden="true"
          data-time-label=""
          style={{ transform: `translateY(clamp(0px, ${look.y * height}px - 50%, ${height}px - 100%))` }}
          className="pointer-events-none absolute top-0 right-8 z-10 block w-max max-w-60 rounded-lg border border-border bg-popover px-3 py-2 text-sm text-popover-foreground shadow-lg pointer-coarse:right-14"
        >
          <span className="block text-xs text-muted-foreground tabular-nums">
            {dayShort(shown.at, now, zone)} {timeOfDay(shown.at, zone)}
          </span>
          <span className={cn("block truncate", loads && "opacity-70")}>{nameOf(shown)}</span>
          {shown.title && shown.first && (
            <span className="block truncate text-xs text-muted-foreground">{shown.first}</span>
          )}
        </span>
      )}
      <span
        aria-hidden="true"
        data-time-grip=""
        onPointerDown={(event) => press(event, true)}
        style={{ transform: `translateY(${(look && drags ? look.y : here) * (height - 44)}px)` }}
        className={cn(
          "absolute top-0 right-1 hidden h-11 w-9 touch-none items-center justify-center rounded-full border border-border bg-popover text-muted-foreground shadow-md",
          "transition-opacity duration-200 pointer-coarse:flex group-focus-visible/rail:pointer-events-auto group-focus-visible/rail:opacity-100",
          seen.moves || drags ? "pointer-events-auto opacity-100" : "pointer-events-none opacity-0",
        )}
      >
        <ChevronsUpDown className="size-4" />
      </span>
    </div>
  );
}
