// The footer's calendar pane as its own small page (`/?surface=menubar-calendar`), for the Mac menu bar panel: the
// same agenda query, content and actions as the footer item, only without the footer around it. The native host
// draws the panel; this page reports when it is ready, how tall it is, and asks the host to open the full calendar.

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { MemoryRouter } from "react-router";
import { Providers, queryClient } from "@/app/providers";
import { PaneActions } from "@/components/PaneActions";
import { CalendarPaneBody, useCalendarPane } from "./CalendarPane";
import { calendarActions } from "./CalendarSummary";

export const MENU_BAR_SURFACE = "menubar-calendar";

type HostMessage = { type: "ready" } | { type: "height"; value: number } | { type: "open-calendar" };
type MessageHandler = { postMessage: (message: HostMessage) => void };

/** The native panel's message handler, or null outside it (a plain browser shows the page and posts nothing). */
function host(): MessageHandler | null {
  const handler = (window as Window & { webkit?: { messageHandlers?: { heinzelMenuBar?: MessageHandler } } }).webkit
    ?.messageHandlers?.heinzelMenuBar;
  return handler && typeof handler.postMessage === "function" ? handler : null;
}

export const postToHost = (message: HostMessage) => {
  try {
    host()?.postMessage(message);
  } catch {
    // The panel closed while the page still ran; nothing listens any more.
  }
};

/** Whether this page load asks for the menu bar surface rather than the app. */
export const isMenuBarSurface = (location: Location = window.location) =>
  new URLSearchParams(location.search).get("surface") === MENU_BAR_SURFACE;

function useMinuteClock(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const tick = window.setInterval(() => setNow(Date.now()), 15_000);
    return () => window.clearInterval(tick);
  }, []);
  return now;
}

export function MenuBarCalendar() {
  const now = useMinuteClock();
  const pane = useCalendarPane(now);
  const root = useRef<HTMLElement>(null);
  useEffect(() => postToHost({ type: "ready" }), []);
  useLayoutEffect(() => {
    const element = root.current;
    if (!element) return;
    const report = () => postToHost({ type: "height", value: Math.ceil(element.getBoundingClientRect().height) });
    const observer = new ResizeObserver(report);
    observer.observe(element);
    report();
    return () => observer.disconnect();
  }, []);
  return (
    <section ref={root} aria-label="Calendar summary" className="text-ui text-foreground">
      <CalendarPaneBody pane={pane} now={now} />
      <div className="px-3 pb-3">
        <PaneActions>
          {calendarActions({
            active: pane.active,
            upcoming: pane.upcoming,
            onOpen: () => postToHost({ type: "open-calendar" }),
            writable: pane.agenda.data?.writable,
            full: pane.full,
          })}
        </PaneActions>
      </div>
    </section>
  );
}

/** The page root: the app's providers and a router for links inside the pane, without the shell. */
export function MenuBarSurface() {
  return (
    <Providers client={queryClient()}>
      <MemoryRouter>
        <MenuBarCalendar />
      </MemoryRouter>
    </Providers>
  );
}
