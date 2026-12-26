// A Today card with several views (WidgetViews): swipe between them, pull them with the mouse (grabStrips), or use the dots, the arrows or Left and Right.
// The choice is kept per card with the hidden-widgets preference (`hz system ui select`), so every browser agrees.
// All views arrive in the card's one refresh; only the view showing is redrawn with it.
import { useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import {
  type KeyboardEvent,
  memo,
  type ReactNode,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { api, type SchemaWidgetEntry, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { useKeepsPage } from "@/lib/useKeepsPage";
import { cn } from "@/lib/utils";

/** One slide of a card or pane: what its dot is called, and what it draws. */
type View<Widget> = { id: string; label: string; widget: Widget };

/** How long a view must stay before it is written, so swiping through several writes once. */
export const REMEMBER_AFTER = 600;

/** How long a glide may stand still before it counts as stopped on its way. */
const STOPPED_AFTER = 200;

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
      queries.setQueryData<SchemaWidgetEntry[]>(keys.ui.widgets, (old) => old?.map(remember), {
        updatedAt: queries.getQueryState(keys.ui.widgets)?.dataUpdatedAt,
      });
      queries.setQueryData<SchemaWidgetEntry>(keys.ui.widget(entry.id), (old) => old && remember(old), {
        updatedAt: queries.getQueryState(keys.ui.widget(entry.id))?.dataUpdatedAt,
      });
      // A failed write only costs the memory of it; the view stays as picked.
      void unwrap(api.POST("/system/ui/select", { params: { query: { item: entry.id, view } } })).catch(() => {});
    };
    pending.current = { timer: window.setTimeout(write, REMEMBER_AFTER), write };
  };
  return { index, choose };
}

/** A view that isn't showing keeps what it drew last. */
const Slide = memo(
  <Widget,>({
    view,
    active,
    render,
  }: {
    view: View<Widget>;
    active: boolean;
    render: (widget: Widget, active: boolean) => ReactNode;
  }) => render(view.widget, active),
  // It is drawn once more as it leaves, so what it does only while showing can stop.
  (previous, next) => !previous.active && !next.active,
) as <Widget>(props: {
  view: View<Widget>;
  active: boolean;
  render: (widget: Widget, active: boolean) => ReactNode;
}) => ReactNode;

const ARROW =
  "size-6 opacity-0 focus-visible:opacity-100 aria-disabled:cursor-default aria-disabled:text-muted-foreground/30 group-focus-within/card:opacity-100 group-hover/card:opacity-100 [@media(hover:none)]:invisible";

export function ViewSwitcher<Widget>({
  title,
  views,
  index,
  choose,
  arrows = ARROW,
  children,
}: Readonly<{
  title: string;
  views: View<Widget>[];
  index: number;
  choose: (index: number) => void;
  /** The arrows' look; by default they show on hovering a card. */
  arrows?: string;
  children: (widget: Widget, active: boolean) => ReactNode;
}>) {
  const id = useId();
  const strip = useRef<HTMLDivElement>(null);
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  // Where a scroll this component started is heading; its in-between positions choose nothing.
  const heading = useRef<number | null>(null);
  const standing = useRef(0);
  const swiped = useRef<number | null>(null);
  const placed = useRef(false);
  const [said, setSaid] = useState("");

  // The browser ends a glide when it brings something into view itself, such as what Tab has just reached. The strip then
  // falls back to the view before, while the dot shows the chosen one: so it goes there once more, at once.
  const waitForIt = useCallback(() => {
    window.clearTimeout(standing.current);
    standing.current = window.setTimeout(() => {
      const [element, left] = [strip.current, heading.current];
      heading.current = null;
      if (!element || left === null || Math.abs(element.scrollLeft - left) < 2) return;
      element.style.scrollBehavior = "auto";
      element.scrollLeft = left;
      element.style.scrollBehavior = "";
    }, STOPPED_AFTER);
  }, []);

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
    waitForIt();
  }, [index, waitForIt]);
  useEffect(() => () => window.clearTimeout(standing.current), []);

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
      else waitForIt();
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
  const keepsWidth = useKeepsPage(strip, index);

  return (
    // biome-ignore lint/a11y/useSemanticElements: a carousel is a labelled group, not a set of form fields
    <div
      role="group"
      aria-roledescription="carousel"
      aria-label={title}
      onKeyDown={onKeyDown}
      className="flex min-w-0 flex-col gap-2"
    >
      <div
        ref={strip}
        data-view-strip=""
        // The card takes focus here, so Left and Right work on it and the scrolling area is reachable.
        // biome-ignore lint/a11y/noNoninteractiveTabindex: a scrolling area has to be reachable by keyboard
        tabIndex={0}
        onScroll={() => keepsWidth() && onScroll()}
        onPointerDown={byHand}
        onTouchStart={byHand}
        onWheel={byHand}
        // A sign (AboutNumbers) stands in the corner, a little above the head line: the strip would cut its top off.
        className="flex min-w-0 cursor-grab snap-x snap-mandatory has-[[data-about]]:-mt-1.5 has-[[data-about]]:pt-1.5 overflow-x-auto overflow-y-hidden scroll-smooth [scrollbar-width:none] motion-reduce:scroll-auto [&::-webkit-scrollbar]:hidden"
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
            className="w-full min-w-0 shrink-0 snap-start snap-always"
          >
            <Slide view={view} active={i === index} render={children} />
          </div>
        ))}
      </div>
      <div data-view-controls="" className="flex items-center justify-center gap-1">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={t("contrib.views.previous")}
          title={t("contrib.views.previous")}
          aria-disabled={index === 0}
          onClick={() => go(index - 1)}
          className={arrows}
        >
          <ChevronLeft aria-hidden />
        </Button>
        <div role="tablist" aria-label={t("contrib.views")} className="flex items-center">
          {views.map((view, i) => (
            <Button
              key={view.id}
              ref={(element) => {
                tabs.current[i] = element;
              }}
              type="button"
              variant="ghost"
              size="icon"
              role="tab"
              aria-selected={i === index}
              aria-controls={`${id}-${view.id}`}
              aria-label={view.label}
              title={view.label}
              tabIndex={i === index ? 0 : -1}
              onClick={() => go(i)}
              className="size-6"
            >
              {/* The shown view's dot is longer, not only another colour. */}
              <span
                aria-hidden
                className={cn("h-1.5 rounded-full", i === index ? "w-4 bg-primary" : "w-1.5 bg-muted-foreground/60")}
              />
            </Button>
          ))}
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={t("contrib.views.next")}
          title={t("contrib.views.next")}
          aria-disabled={index === views.length - 1}
          onClick={() => go(index + 1)}
          className={arrows}
        >
          <ChevronRight aria-hidden />
        </Button>
      </div>
      <span className="sr-only" aria-live="polite">
        {said}
      </span>
    </div>
  );
}
