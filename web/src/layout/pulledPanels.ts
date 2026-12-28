// The panels around the page go by hand as their buttons do. The left column folds to its icons and opens again; the
// chat's top row takes the chat away to the right, and below the page it brings the panel up and down again.
import { type RefObject, useEffect, useRef } from "react";
import { flushSync } from "react-dom";
import { pulls } from "@/lib/pull";
import { slide } from "@/lib/pullAway";

const between = (low: number, value: number, high: number) => Math.max(low, Math.min(high, value));

/** The chat beside the page: its top row takes it away to the right, and `close` closes it. */
export function pullChat(workspace: HTMLElement, close: () => void): () => void {
  let chat: ReturnType<typeof slide> | null = null;
  const stop = pulls(workspace, {
    by: ".chat-panel-header",
    reach: () => workspace.offsetWidth,
    rest: () => chat?.rest(),
    take: (row) => {
      chat = slide(row.closest("aside") ?? workspace);
    },
    follow: (by) => chat?.follow(Math.max(0, by)),
    letGo: (way) => (way > 0 ? chat?.out(way, close) : chat?.back()),
  });
  return () => {
    stop();
    chat?.clear();
  };
}

/** The longest a scroll may take before it counts as arrived. */
const SETTLE = 700;

/**
 * The panel below the page: its top rows bring it up over the page, and down until the page is all there is. While the
 * page is chosen only the row of tabs stands there; `choose` says that a panel is wanted (true) or the page.
 *
 * A chat has the whole screen instead, before the page, so there is nothing to scroll: it moves as a sheet does.
 */
export function pullPanel(workspace: HTMLElement, scroller: HTMLElement, choose: (panel: boolean) => void): () => void {
  let from = 0;
  let page = false;
  /** Ends the scroll that is under way: arrived, or given up. */
  let arrive: ((there: boolean) => void) | null = null;
  /** Where a chat that has the whole screen stood as it was taken, from the top. */
  let stood = 0;
  const chosen = () => workspace.dataset.active !== "page";
  const alone = () => workspace.dataset.chatAlone !== undefined;
  const put = (top: number | null) => {
    workspace.style.transition = "";
    workspace.style.transform = top ? `translateY(${top}px)` : "";
  };
  /** The chat glides to `top`, and then the page is chosen where that is below it. */
  const glide = (top: number, page: boolean) => {
    const done = (event?: Event) => event?.target === workspace && arrive?.(true);
    const timer = window.setTimeout(() => arrive?.(true), SETTLE);
    arrive = (there) => {
      arrive = null;
      window.clearTimeout(timer);
      workspace.removeEventListener("transitionend", done);
      put(null);
      if (there && page) choose(false);
    };
    workspace.addEventListener("transitionend", done);
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return arrive(true);
    workspace.style.transition = "transform 250ms ease-out";
    workspace.style.transform = `translateY(${top}px)`;
  };
  const up = () => Math.min(workspace.offsetTop, scroller.scrollHeight - scroller.clientHeight);
  const down = () => Math.max(0, workspace.offsetTop - scroller.clientHeight);
  const stop = pulls(workspace, {
    axis: "y",
    by: ".workspace-tabs, .chat-panel-header",
    reach: () => scroller.clientHeight,
    rest: () => arrive?.(true),
    take: () => {
      from = scroller.scrollTop;
      page = !chosen();
      stood = page ? workspace.getBoundingClientRect().top - scroller.getBoundingClientRect().top : 0;
    },
    follow: (by) => {
      if (by < 0 && !chosen()) choose(true);
      if (alone()) return put(between(0, stood + by, page ? stood : scroller.clientHeight));
      scroller.scrollTop = between(Math.min(from, down()), from - by, Math.max(from, up()));
    },
    letGo: (way) => {
      if (alone()) {
        const goes = way === 0 ? page : way > 0;
        return glide(goes ? (page ? stood : scroller.clientHeight) : 0, goes);
      }
      put(null);
      const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
      const top = way === 0 ? from : way > 0 ? down() : up();
      scroller.scrollTo({ top, behavior: still ? "auto" : "smooth" });
      if (!chosen() || way < 0 || (way === 0 && !page)) return;
      // Only once it is there: without the panel there is less to scroll, and the page would jump.
      const done = () => arrive?.(true);
      const timer = window.setTimeout(done, SETTLE);
      scroller.addEventListener("scrollend", done);
      arrive = (there) => {
        arrive = null;
        window.clearTimeout(timer);
        scroller.removeEventListener("scrollend", done);
        if (there) choose(false);
      };
    },
  });
  return () => {
    stop();
    arrive?.(false);
  };
}

/** The left column beside the page: to the left it folds to its icons, to the right it opens. */
export function pullColumn(column: HTMLElement, open: boolean, choose: (open: boolean) => void): () => void {
  const icons = () => 3.5 * (Number.parseFloat(getComputedStyle(document.documentElement).fontSize) || 16);
  const whole = () => Number.parseFloat(getComputedStyle(column).getPropertyValue("--nav-expanded-width")) || 256;
  let content: HTMLElement | null = null;
  const give = () => {
    for (const name of ["transition", "width", "overflow"]) column.style.removeProperty(name);
    content?.style.removeProperty("min-width");
  };
  const stop = pulls(column, {
    kind: "sheet",
    reach: () => whole() - icons(),
    // What stands in it keeps its width and is cut off, or its rows run into each other on the way.
    take: () => {
      content = column.firstElementChild as HTMLElement | null;
      content?.style.setProperty("min-width", `${open ? whole() : icons()}px`);
      column.style.overflow = "clip";
      column.style.transition = "none";
    },
    follow: (by) => {
      column.style.width = `${between(icons(), (open ? whole() : icons()) + by, whole())}px`;
    },
    letGo: (way) => {
      if (way > 0 !== open && way !== 0) choose(way > 0);
      give();
    },
  });
  return () => {
    stop();
    give();
  };
}

/** Starts them for the layout that stands: the chat beside the page or below it, the column where there is one. */
export function usePulledPanels({
  workspace,
  scroller,
  column,
  place,
  navOpen,
  onNavigation,
  onCloseChat,
  onPanel,
}: {
  workspace: RefObject<HTMLElement | null>;
  scroller: RefObject<HTMLElement | null>;
  column: RefObject<HTMLElement | null>;
  /** Where the panel is; null while there is none, or the terminal has the whole window. */
  place: "beside" | "below" | null;
  /** Whether the column is open; null where a drawer stands for it. */
  navOpen: boolean | null;
  onNavigation: (open: boolean) => void;
  onCloseChat: () => void;
  /** Below the page: a panel is wanted, or the page alone. */
  onPanel: (wanted: boolean) => void;
}): void {
  const does = useRef({ onNavigation, onCloseChat, onPanel });
  does.current = { onNavigation, onCloseChat, onPanel };
  useEffect(() => {
    const [panel, box] = [workspace.current, scroller.current];
    if (!panel || !box || !place) return;
    // Drawn before it stands in its place again.
    return place === "beside"
      ? pullChat(panel, () => flushSync(does.current.onCloseChat))
      : pullPanel(panel, box, (wanted) => flushSync(() => does.current.onPanel(wanted)));
  }, [workspace, scroller, place]);
  useEffect(() => {
    const aside = column.current;
    if (!aside || navOpen === null) return;
    return pullColumn(aside, navOpen, (open) => flushSync(() => does.current.onNavigation(open)));
  }, [column, navOpen]);
}
