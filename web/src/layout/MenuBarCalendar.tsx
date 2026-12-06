// The footer's calendar pane as its own small page (`/?surface=menubar-calendar`), for the Mac menu bar panel: the
// same agenda query, content and actions as the footer item, only without the footer around it. The native host
// draws the panel; this page reports when it is ready, how tall it is, and asks the host to open the full calendar.

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { MemoryRouter } from "react-router";
import { Providers, queryClient } from "@/app/providers";
import { PaneActions } from "@/components/PaneActions";
import { CalendarPaneBody, useCalendarPane } from "./CalendarPane";
import { calendarActions } from "./CalendarSummary";
import { QuickEntry } from "./QuickEntry";

/** The Mac app's panel draws its own quick entry and shows only the calendar page. */
export const MENU_BAR_SURFACE = "menubar-calendar";
/** The Electron panel shows the whole panel: the quick entry and the calendar. */
export const MENU_BAR_PANEL_SURFACE = "menubar";

type HostMessage =
  | { type: "ready" }
  | { type: "height"; value: number }
  | { type: "open-calendar" }
  | { type: "open-chat"; session: string }
  | { type: "close" };
type MessageHandler = { postMessage: (message: HostMessage) => void };
type HostWindow = Window & {
  webkit?: { messageHandlers?: { heinzelMenuBar?: MessageHandler } };
  heinzelDesktop?: { menuBar?: { post?: (message: HostMessage) => void } };
};

/** The panel's host: the Mac app's message handler or the Electron preload; null in a plain browser. */
function host(): MessageHandler | null {
  const view = window as HostWindow;
  const handler = view.webkit?.messageHandlers?.heinzelMenuBar;
  if (handler && typeof handler.postMessage === "function") return handler;
  const post = view.heinzelDesktop?.menuBar?.post;
  return typeof post === "function" ? { postMessage: post } : null;
}

export const postToHost = (message: HostMessage) => {
  try {
    host()?.postMessage(message);
  } catch {
    // The panel closed while the page still ran; nothing listens any more.
  }
};

/** The panel's own mode from `?mode=light|dark`, else null (the page then keeps the workspace's mode). */
export function menuBarMode(location: Location = window.location): "light" | "dark" | null {
  const mode = new URLSearchParams(location.search).get("mode");
  return mode === "light" || mode === "dark" ? mode : null;
}

/** Which menu bar surface this page load asks for, or null for the app. */
export function menuBarSurface(location: Location = window.location): "calendar" | "panel" | null {
  const surface = new URLSearchParams(location.search).get("surface");
  return surface === MENU_BAR_SURFACE ? "calendar" : surface === MENU_BAR_PANEL_SURFACE ? "panel" : null;
}

/** Whether this page load asks for a menu bar surface rather than the app. */
export const isMenuBarSurface = (location: Location = window.location) => menuBarSurface(location) !== null;

/** Report this element's height to the host, so the panel fits its content. */
function useReportedHeight(element: React.RefObject<HTMLElement | null>, enabled = true) {
  useLayoutEffect(() => {
    const node = element.current;
    if (!enabled || !node) return;
    const report = () => postToHost({ type: "height", value: Math.ceil(node.getBoundingClientRect().height) });
    const observer = new ResizeObserver(report);
    observer.observe(node);
    report();
    return () => observer.disconnect();
  }, [element, enabled]);
}

function useMinuteClock(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const tick = window.setInterval(() => setNow(Date.now()), 15_000);
    return () => window.clearInterval(tick);
  }, []);
  return now;
}

export function MenuBarCalendar({ embedded = false }: { embedded?: boolean }) {
  const now = useMinuteClock();
  const pane = useCalendarPane(now);
  const root = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!embedded) postToHost({ type: "ready" });
  }, [embedded]);
  useReportedHeight(root, !embedded);
  return (
    <section ref={root} aria-label="Calendar summary" className="text-ui text-foreground">
      <CalendarPaneBody pane={pane} now={now} heading={embedded} selection={!embedded} />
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

/** The Electron panel: the shared quick entry above the calendar pane. */
export function MenuBarPanel() {
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => postToHost({ type: "ready" }), []);
  useReportedHeight(root);
  // Escape closes the panel from anywhere in it; the quick entry handles its own first.
  useEffect(() => {
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented) postToHost({ type: "close" });
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, []);
  return (
    <div ref={root} className="space-y-3 p-3">
      <QuickEntry
        onOpenChat={(session) => postToHost({ type: "open-chat", session })}
        onClose={() => postToHost({ type: "close" })}
      />
      <MenuBarCalendar embedded />
    </div>
  );
}

/** The page root: the app's providers and a router for links inside the pane, without the shell. */
export function MenuBarSurface({ surface = "calendar" }: { surface?: "calendar" | "panel" }) {
  return (
    <Providers client={queryClient()}>
      <MemoryRouter>{surface === "panel" ? <MenuBarPanel /> : <MenuBarCalendar />}</MemoryRouter>
    </Providers>
  );
}
