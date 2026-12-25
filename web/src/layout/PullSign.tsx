// The sign of a pull at the page's top: it comes out from under the header with the finger, changes once letting go
// refreshes, turns while hz reads, and goes. The words are for screen readers; what could not be read is said to all.
import { useQueryClient } from "@tanstack/react-query";
import { ArrowDown, RefreshCw } from "lucide-react";
import { type RefObject, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { type MessageKey, t } from "@/i18n";
import { followPulls, POINT, signAt } from "@/lib/pullToRefresh";
import { type Round, readAgain, useRound } from "@/lib/readAgain";
import { cn } from "@/lib/utils";

/** How long the words stay, in milliseconds. */
export const WORDS_MS = 5000;

const WORDS: Partial<Record<Round["stage"], MessageKey>> = {
  reading: "again.reading",
  new: "again.new",
  slow: "again.slow",
  part: "again.part",
  none: "again.none",
};

type Props = {
  /** The page, where a pull begins. */
  page: RefObject<HTMLElement | null>;
  /** What scrolls it: it alone, or the page with the workspace below it. */
  box: RefObject<HTMLElement | null>;
  /** The header shows no turning Refresh of its own: the sign also stands for one from its menu. */
  alone: boolean;
};

/** Stands right under the header, in either layout. */
export function PullSign({ page, box, alone }: Readonly<Props>) {
  const client = useQueryClient();
  const round = useRound();
  const sign = useRef<HTMLDivElement>(null);
  const reading = round.stage === "reading" && (alone || round.by === "pull");
  const busy = useRef(false);
  busy.current = round.stage === "reading";

  /** Written past React: the finger moves more often than a page can be drawn. */
  const place = useCallback((pulled: number, follows: boolean) => {
    const element = sign.current;
    if (!element) return;
    element.style.transform = pulled > 0 ? `translateY(${signAt(pulled).toFixed(1)}px)` : "";
    element.toggleAttribute("data-follows", follows);
    element.toggleAttribute("data-ready", pulled >= POINT);
  }, []);

  useEffect(() => {
    if (!page.current || !box.current) return;
    return followPulls({
      region: page.current,
      box: box.current,
      ready: () => !busy.current,
      onMove: (pulled) => place(pulled, true),
      onEnd: (asked) => {
        if (asked) void readAgain(client, "pull");
        else place(0, false);
      },
    });
  }, [client, page, box, place]);
  useLayoutEffect(() => place(reading ? POINT : 0, false), [reading, place]);

  const [told, setTold] = useState(0);
  useEffect(() => {
    if (round.stage === "rest" || round.stage === "reading") return;
    const timer = window.setTimeout(() => setTold(round.count), WORDS_MS);
    return () => window.clearTimeout(timer);
  }, [round]);
  const words = told === round.count ? undefined : WORDS[round.stage];
  const failed = round.stage === "part" || round.stage === "none";

  return (
    <div data-pull-sign={round.stage} className="pointer-events-none relative z-30 h-0">
      <div aria-hidden className="absolute inset-x-0 top-0 h-32 overflow-clip">
        <div
          ref={sign}
          className={cn(
            "group absolute -top-12 left-1/2 -ml-5 grid size-10 place-items-center rounded-full border border-border bg-popover text-icon shadow-md",
            "data-ready:border-primary data-ready:bg-primary data-ready:text-primary-foreground",
            "motion-safe:transition-transform motion-safe:duration-200 data-follows:transition-none",
          )}
        >
          <ArrowDown className="size-5 group-data-ready:hidden" />
          <RefreshCw className={cn("hidden size-5 group-data-ready:block", reading && "motion-safe:animate-spin")} />
        </div>
      </div>
      <p
        role="status"
        className={cn(
          // Under the note of a page that says since when it is not fresh (`NotFresh`).
          failed && words
            ? "absolute top-10 left-1/2 w-max max-w-[calc(100%-2rem)] -translate-x-1/2 rounded-xl border border-border bg-popover px-3 py-2 text-sm shadow-xl"
            : "sr-only",
        )}
      >
        {words && t(words)}
      </p>
    </div>
  );
}
