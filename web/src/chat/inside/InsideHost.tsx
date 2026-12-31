// The one "Inside NAME" of the app (ADR 0242). It is mounted here, beside the page and the chat, and its element is
// moved to where it is to be seen: small at the chat, large in the page's place. So the open tab, what is being read
// and half-typed words stay when somebody makes it large or small, and there are never two of it. Closed, it is gone,
// unless somebody left unsaved words in it: then it waits here with them, nowhere on the screen.
import { type ComponentProps, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { type NavigateFunction, type SetURLSearchParams, useLocation, useNavigate } from "react-router";
import { useNewestAddress, useNewestParams, useSearchParams } from "@/lib/address";
import { OPEN_CHAT, useOpenChat } from "@/lib/chatIntent";
import { focusInPane } from "@/lib/paneFocus";
import { holdPlace } from "./holdPlace";
import { Inside } from "./Inside";
import { useKnown } from "./known";
import {
  askFor,
  atPart,
  goesOn,
  type InsideTab,
  isQuiet,
  largeIn,
  OPEN,
  openBeside,
  PARAM,
  type Part,
  partAsked,
  partOf,
  QUIETLY,
  REVIEWS,
  tabIn,
} from "./parts";
import { focusOpener, setInside, setLarge, useInsideShown } from "./place";
import { type Slot, useSlot } from "./slots";
import { useHeld, ViewOf } from "./unsaved";

/** What a chat's link holds beside the Heinzel itself; for another one it says nothing. */
const OF_CHAT = ["chat", "agent-chat", "approval-chat", "approval-request", "agent-open-request"];

/** The page one was on before the large view: closing it leads back there. */
let before = { pathname: "/", search: "" };

const menuOpen = () => document.activeElement?.closest('[role="dialog"], [aria-haspopup][aria-expanded="true"]');

/**
 * The large view and the chat are always about the same Heinzel. Whoever opens another one large takes the chat along;
 * whoever goes to another one's chat takes the view along, with the same tab.
 */
function useOneHeinzel(navigate: NavigateFunction): void {
  const newest = useNewestAddress();
  const { pathname, search, state } = useLocation();
  const was = useRef({ pathname: "", chat: "" as string | null });
  useLayoutEffect(() => {
    const params = new URLSearchParams(search);
    // Changed again meanwhile: what is drawn next decides, and nothing of it is taken back here.
    const now = newest();
    if (now.pathname !== pathname || now.search !== search) return;
    const chat = params.get("chat");
    const { current: last } = was;
    was.current = { pathname, chat };
    const page = largeIn(pathname);
    if (page === null) {
      before = { pathname, search };
      return;
    }
    if (!chat || chat === page) return;
    if (last.pathname === pathname && last.chat !== chat) {
      params.delete(OPEN);
      for (const key of REVIEWS) params.delete(key);
      navigate({ pathname: `/heinzel/${chat}`, search: params.toString() }, { replace: true, state: goesOn(state) });
      return;
    }
    for (const key of OF_CHAT) params.delete(key);
    navigate({ pathname, search: params.toString() }, { replace: true, state });
  }, [pathname, search, state, navigate, newest]);
}

/**
 * At a Heinzel's own address a link to a part of it, in its chat or elsewhere, moves the view and is no step of the
 * history, as a press on a tab is none: one Back still leaves it. Where the chat covers the page, the part comes over
 * the chat instead of behind it. Heard before the link itself hears the press.
 */
function usePartLinks(sessionId: string | null, pageSeen: boolean, setParams: SetURLSearchParams): void {
  useEffect(() => {
    if (sessionId === null) return;
    const click = (event: MouseEvent) => {
      const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>("a[href]") : null;
      const elsewhere = event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey;
      if (!link || link.target || elsewhere || event.defaultPrevented) return;
      const part = partOf(link.href, sessionId);
      if (!part) return;
      event.preventDefault();
      if (pageSeen) return setParams((now) => atPart(now, part), { replace: true, state: QUIETLY });
      openBeside(tabIn(part), null, part.get(OPEN));
      setInside(true);
    };
    window.addEventListener("click", click, true);
    return () => window.removeEventListener("click", click, true);
  }, [sessionId, pageSeen, setParams]);
}

/** The title takes the focus; while the splash still covers the app, as soon as it is gone and nothing else has it. */
function land(title: HTMLElement): () => void {
  title.focus({ preventScroll: true });
  const app = title.closest("[inert]");
  if (app?.id !== "root") return () => {};
  const waits = new MutationObserver(() => {
    if (app.hasAttribute("inert")) return;
    waits.disconnect();
    if (document.activeElement === document.body) title.focus({ preventScroll: true });
  });
  waits.observe(app, { attributeFilter: ["inert"] });
  return () => waits.disconnect();
}

/** Closed, or another Heinzel's is shown: it has no place, and nothing in it can be pressed. */
const AWAY = {
  target: null,
  away: true,
  size: "beside",
  known: null,
  chatSeen: false,
  sheet: false,
  makeLarge: null,
  makeSmall: null,
  onClose: () => {},
  toChat: null,
  go: null,
} as const;

type ViewProps = ComponentProps<typeof Inside> & {
  /** Where it is to be seen now; null between two places, or while it is away. */
  target: Slot | null;
  away: boolean;
};

/** One Heinzel's view in an element of its own, which is moved from place to place. */
function View({ target, away, ...inside }: Readonly<ViewProps>) {
  const { sessionId } = inside;
  const large = inside.size === "page";
  const quiet = isQuiet(useLocation().state);
  const [host] = useState(() => document.createElement("div"));
  const held = useRef<ReturnType<typeof holdPlace> | null>(null);
  useLayoutEffect(() => {
    held.current = holdPlace(host);
    return () => {
      held.current?.stop();
      host.remove();
    };
  }, [host]);
  /** It stood on the page last: one that comes there says to a screen reader where one has landed. */
  const landed = useRef(false);
  const landing = useRef(() => {});
  useEffect(() => () => landing.current(), []);
  useLayoutEffect(() => {
    host.className = large ? "contents" : "flex min-h-0 flex-1 flex-col";
    if (away) {
      host.remove();
      held.current?.closed();
    } else if (target && host.parentElement !== target.at) {
      target.at.appendChild(host);
      // A press that leads to one part of it says itself what comes into sight.
      if (!partAsked()) held.current?.restore();
    }
    if (landed.current === large) return;
    landed.current = large;
    landing.current();
    if (!large || quiet || partAsked() || menuOpen() || focusInPane()) return;
    const title = host.querySelector<HTMLElement>("[data-inside-title]");
    if (title) landing.current = land(title);
  }, [host, target, away, large, quiet]);
  return createPortal(
    <ViewOf value={sessionId}>
      <Inside {...inside} />
    </ViewOf>,
    host,
  );
}

type Props = {
  /** The page and the chat stand beside each other, so the view can be small or large. */
  beside: boolean;
  /** The page is on the screen, not behind a chat that has all of it. */
  pageSeen: boolean;
  /** The chat is on the screen. */
  chatSeen: boolean;
  /** The small view covers the chat. */
  sheet?: boolean;
};

export function InsideHost({ beside, pageSeen, chatSeen, sheet = false }: Readonly<Props>) {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [, setParams] = useSearchParams();
  const newest = useNewestParams();
  useOneHeinzel(navigate);
  const known = useKnown();
  const shown = useInsideShown();
  const held = useHeld();
  const [page, small] = [useSlot("page"), useSlot("small")];
  // Between two places, as while the page is still being loaded, it is kept as it is.
  const last = useRef<string | null>(null);
  const route = largeIn(pathname);
  const besideChat = shown ? (small?.sessionId ?? known?.sessionId) : undefined;
  const sessionId = page?.sessionId ?? besideChat ?? (route !== null && route === last.current ? route : null);
  last.current = sessionId;
  const of = (slot: typeof page) => (slot?.sessionId === sessionId ? slot : null);
  const target = pageSeen ? (of(page) ?? of(small)) : (of(small) ?? of(page));
  const large = target !== null && target === page;

  const go = useCallback(
    (tab: InsideTab, part?: Part) => {
      setParams((now) => atPart(now, [[PARAM, tab]]), { replace: true, state: QUIETLY, preventScrollReset: true });
      askFor(part ?? null);
    },
    [setParams],
  );
  const leave = useCallback(
    (goesSmall: boolean) => {
      setInside(goesSmall);
      const search = new URLSearchParams(before.search);
      search.delete("settings");
      if (sessionId && (goesSmall || search.has("chat"))) {
        for (const key of OF_CHAT) search.delete(key);
        search.set("chat", sessionId);
      }
      navigate(
        { pathname: before.pathname, search: search.toString() },
        { state: goesSmall ? { inside: "beside" } : null },
      );
      if (goesSmall) window.dispatchEvent(new Event(OPEN_CHAT));
      else focusOpener();
    },
    [navigate, sessionId],
  );
  useLayoutEffect(() => {
    if (!large) return;
    setLarge({ go, leave: () => leave(false) });
    return () => setLarge(null);
  }, [large, go, leave]);
  usePartLinks(route !== null && route === sessionId ? route : null, pageSeen, setParams);
  const openChat = useOpenChat();
  const makeLarge = (tab: InsideTab) => {
    const search = atPart(newest(), [[PARAM, tab]]).toString();
    navigate({ pathname: `/heinzel/${sessionId}`, search }, { state: QUIETLY });
  };
  const here = {
    target,
    away: false,
    size: large ? "page" : "beside",
    known: known?.sessionId === sessionId ? known : null,
    chatSeen: chatSeen && known?.sessionId === sessionId,
    sheet: sheet && !large,
    makeLarge: beside && !large ? makeLarge : null,
    makeSmall: beside && large ? () => leave(true) : null,
    onClose: () => (large ? leave(false) : setInside(false)),
    toChat: large && sessionId !== null ? () => openChat(sessionId) : null,
    go: large ? go : null,
  } as const;
  // One list, so that a view stays the same one when it is put away and shown again.
  const views = sessionId === null || held.includes(sessionId) ? held : [sessionId, ...held];
  return views.map((one) => <View key={one} sessionId={one} {...(one === sessionId ? here : AWAY)} />);
}
