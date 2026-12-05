// A Today card with several views (WidgetViews): swipe between them, or use the dots, the arrows or Left and Right.
// The choice is kept per card with the hidden-widgets preference (`hz system ui select`), so every browser agrees.
// All views arrive in the card's one refresh; only the view showing is redrawn with it.
import { useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { type KeyboardEvent, memo, type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { api, type SchemaWidgetEntry, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

type View = NonNullable<SchemaWidgetEntry["views"]>[number];

/** How long a view must stay before it is written, so swiping through several writes once. */
export const REMEMBER_AFTER = 600;

/** Which view of a card shows, and how to change it: what was just picked, else what is remembered, else the first. */
export function useViewChoice(entry: SchemaWidgetEntry): { index: number; choose: (index: number) => void } {
  const queries = useQueryClient();
  const [picked, setPicked] = useState<string | null>(null);
  const pending = useRef<{ timer: number; write: () => void } | null>(null);
  const views = entry.views ?? [];
  const index = Math.max(
    0,
    views.findIndex((view) => view.id === (picked ?? entry.selected)),
  );
  // Leaving the page within the wait still writes the choice.
  useEffect(
    () => () => {
      if (!pending.current) return;
      window.clearTimeout(pending.current.timer);
      pending.current.write();
    },
    [],
  );
  const choose = (next: number) => {
    const view = views[next]?.id;
    if (!view || next === index) return;
    setPicked(view);
    if (pending.current) window.clearTimeout(pending.current.timer);
    const write = () => {
      pending.current = null;
      // The cached entries carry the choice too, so coming back to Today shows it before the next refresh.
      const remember = (old: SchemaWidgetEntry) => (old.id === entry.id ? { ...old, selected: view } : old);
      for (const key of [
        ["ui", "widgets"],
        ["ui", "widgets", entry.id],
      ]) {
        queries.setQueryData<SchemaWidgetEntry | SchemaWidgetEntry[]>(
          key,
          (old) => old && (Array.isArray(old) ? old.map(remember) : remember(old)),
          { updatedAt: queries.getQueryState(key)?.dataUpdatedAt },
        );
      }
      // A failed write only costs the memory of it; the view stays as picked.
      void unwrap(api.POST("/system/ui/select", { params: { query: { item: entry.id, view } } })).catch(() => {});
    };
    pending.current = { timer: window.setTimeout(write, REMEMBER_AFTER), write };
  };
  return { index, choose };
}

/** A view that isn't showing keeps what it drew last. */
const Slide = memo(
  ({ view, render }: { view: View; active: boolean; render: (widget: View["widget"]) => ReactNode }) =>
    render(view.widget),
  (_, next) => !next.active,
);

const ARROW =
  "flex size-6 items-center justify-center rounded text-muted-foreground opacity-0 hover:bg-accent/60 focus-visible:opacity-100 aria-disabled:cursor-default aria-disabled:text-muted-foreground/30 group-focus-within/card:opacity-100 group-hover/card:opacity-100 [@media(hover:none)]:invisible";

export function ViewSwitcher({
  title,
  views,
  index,
  choose,
  children,
}: Readonly<{
  title: string;
  views: View[];
  index: number;
  choose: (index: number) => void;
  children: (widget: View["widget"]) => ReactNode;
}>) {
  const id = useId();
  const strip = useRef<HTMLDivElement>(null);
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  // Where a scroll this component started is heading; its in-between positions choose nothing.
  const heading = useRef<number | null>(null);
  const swiped = useRef<number | null>(null);
  const placed = useRef(false);
  const [said, setSaid] = useState("");

  useLayoutEffect(() => {
    const element = strip.current;
    const bySwipe = swiped.current === index;
    swiped.current = null;
    if (!element?.clientWidth || bySwipe) return;
    const left = index * element.clientWidth;
    // The remembered view is simply there when the card appears; later changes glide unless motion is reduced.
    element.style.scrollBehavior = placed.current ? "" : "auto";
    placed.current = true;
    if (Math.abs(element.scrollLeft - left) < 2) return;
    heading.current = left;
    element.scrollLeft = left;
  }, [index]);

  const say = (next: number) =>
    setSaid(t("contrib.views.shown", { label: views[next]?.label ?? "", n: next + 1, total: views.length }));
  const go = (next: number) => {
    if (next < 0 || next >= views.length || next === index) return;
    say(next);
    choose(next);
  };
  const onScroll = () => {
    const element = strip.current;
    if (!element?.clientWidth) return;
    if (heading.current !== null) {
      if (Math.abs(element.scrollLeft - heading.current) < 2) heading.current = null;
      return;
    }
    const next = Math.round(element.scrollLeft / element.clientWidth);
    if (next === index || !views[next]) return;
    swiped.current = next;
    go(next);
  };
  const byHand = () => {
    heading.current = null;
  };
  const onKeyDown = (event: KeyboardEvent) => {
    const step = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
    if (!step || event.altKey || event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    const next = index + step;
    if (next < 0 || next >= views.length) return;
    // Focus on a dot follows the view, as in any tab list.
    if (tabs.current.includes(event.target as HTMLButtonElement)) tabs.current[next]?.focus();
    go(next);
  };

  return (
    // biome-ignore lint/a11y/useSemanticElements: a carousel is a labelled group, not a set of form fields
    <div
      role="group"
      aria-roledescription="carousel"
      aria-label={title}
      // biome-ignore lint/a11y/noNoninteractiveTabindex: the card takes focus so Left and Right work on it
      tabIndex={0}
      onKeyDown={onKeyDown}
      className="flex min-w-0 flex-col gap-2 rounded"
    >
      <div
        ref={strip}
        data-view-strip=""
        onScroll={onScroll}
        onPointerDown={byHand}
        onTouchStart={byHand}
        onWheel={byHand}
        className="flex min-w-0 snap-x snap-mandatory overflow-x-auto overflow-y-hidden scroll-smooth [scrollbar-width:none] motion-reduce:scroll-auto"
      >
        {views.map((view, i) => (
          <div
            key={view.id}
            id={`${id}-${view.id}`}
            role="tabpanel"
            aria-label={view.label}
            data-view={view.id}
            inert={i !== index}
            aria-hidden={i !== index}
            className="w-full min-w-0 shrink-0 snap-start snap-always pr-10"
          >
            <Slide view={view} active={i === index} render={children} />
          </div>
        ))}
      </div>
      <div className="flex items-center justify-center gap-1">
        <button
          type="button"
          aria-label={t("contrib.views.previous")}
          aria-disabled={index === 0}
          onClick={() => go(index - 1)}
          className={ARROW}
        >
          <ChevronLeft aria-hidden className="size-4" />
        </button>
        <div role="tablist" aria-label={t("contrib.views")} className="flex items-center">
          {views.map((view, i) => (
            <button
              key={view.id}
              ref={(element) => {
                tabs.current[i] = element;
              }}
              type="button"
              role="tab"
              aria-selected={i === index}
              aria-controls={`${id}-${view.id}`}
              aria-label={view.label}
              title={view.label}
              tabIndex={i === index ? 0 : -1}
              onClick={() => go(i)}
              className="flex h-6 min-w-6 items-center justify-center rounded"
            >
              {/* The shown view's dot is longer, not only another colour. */}
              <span
                aria-hidden
                className={cn("h-1.5 rounded-full", i === index ? "w-4 bg-primary" : "w-1.5 bg-muted-foreground/60")}
              />
            </button>
          ))}
        </div>
        <button
          type="button"
          aria-label={t("contrib.views.next")}
          aria-disabled={index === views.length - 1}
          onClick={() => go(index + 1)}
          className={ARROW}
        >
          <ChevronRight aria-hidden className="size-4" />
        </button>
      </div>
      <span className="sr-only" aria-live="polite">
        {said}
      </span>
    </div>
  );
}
