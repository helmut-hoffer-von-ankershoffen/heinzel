// Navigation on the left, the screen in the middle, and one panel with the chat and the terminal (ADR 0039, 0045):
// beside the screen when the window leaves it at least 30rem, below it otherwise; never both at once.
import { type CSSProperties, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Outlet, useLocation, useNavigate } from "react-router";
import { AboutDialog } from "@/about/AboutDialog";
import { type MenuAction, onMenuAction } from "@/about/menu";
import { AlertScreen } from "@/alerts/AlertScreen";
import { useConfig } from "@/api/queries";
import { AudioVisualizer } from "@/audio/AudioVisualizer";
import { InsideHost } from "@/chat/inside/InsideHost";
import { isQuiet } from "@/chat/inside/parts";
import { CHAT_LEAST, type ChatPlace, ChatPlaceContext, INSIDE, setInside, useInsideShown } from "@/chat/inside/place";
import { useSlot } from "@/chat/inside/slots";
import { AvatarThemeProvider } from "@/components/AvatarTheme";
import { FOOTER_RELOCATED } from "@/components/FooterLayout";
import { OperationDialog } from "@/components/OperationDialog";
import { ownIcon } from "@/components/PluginIcon";
import { PointHost, pointOffered, startPointing } from "@/features/point/entry";
import { t } from "@/i18n";
import { useSearchParams } from "@/lib/address";
import { clearChatLink, isDurableSession, OPEN_CHAT, OPEN_NEW_CHAT, requestComposerFocus } from "@/lib/chatIntent";
import { keepPlace } from "@/lib/keyboardPlace";
import { placeNotices } from "@/lib/noticePlace";
import { useOperationRun } from "@/lib/operationRun";
import { OverlayTarget } from "@/lib/overlayTarget";
import { PageReads } from "@/lib/pageReads";
import { usePaneFocus } from "@/lib/paneFocus";
import { followPanel } from "@/lib/panelFollow";
import { anchorPress } from "@/lib/pressAnchor";
import { pullAway } from "@/lib/pullAway";
import { CONTENT_MIN, clampSidebar, readSidebarWidth, sidebarMax, writeSidebarWidth } from "@/lib/sidebarWidth";
import { OPEN_TERMINAL } from "@/lib/terminal";
import { useMedia } from "@/lib/useMedia";
import { useWidth } from "@/lib/useWidth";
import { cn } from "@/lib/utils";
import { useVisualViewport } from "@/lib/viewport";
import { anchorWorkspace } from "@/lib/workspaceAnchor";
import { useNativeContract } from "@/native/useNativeContract";
import { NotPairedNotice } from "@/notifications/NotPairedNotice";
import { useNoticeStream } from "@/notifications/useNoticeStream";
import { usePushRegistration } from "@/notifications/usePushRegistration";
import { Onboarding } from "@/onboarding/OnboardingWizard";
import { InstalledView, useViews, ViewSlot } from "@/plugins/Views";
import {
  DRAWER_EVENT,
  drawerHostsPlayer,
  registerSlot,
  useDrawerHostsPlayer,
  useYoutubeDock,
  useYoutubeDrawer,
} from "@/sound/dock";
import { SoundEngine } from "@/sound/SoundEngine";
import { BrowserPanel, desktopBrowserAvailable } from "./BrowserPanel";
import { useBrowserAgents, useCommitAttention } from "./browserAgents";
import { CalendarPanel } from "./CalendarPanel";
import { ChatPanel } from "./ChatPanel";
import { InfoDialog, type Panel } from "./InfoDialog";
import { NavigationButton } from "./NavigationButton";
import { NotificationPanel } from "./NotificationCenter";
import { useNavigationOpen, useNavigationWidth } from "./navigationColumn";
import { PageButton, PhoneNavigation } from "./PhoneNavigation";
import { PullSign } from "./PullSign";
import { PHONE_WIDTH, tightTop, useBarButton } from "./phoneBar";
import { usePulledPanels } from "./pulledPanels";
import { SearchPalette } from "./SearchPalette";
import { SettingsDialog } from "./SettingsDialog";
import { Sidebar, VizStageSlot } from "./Sidebar";
import { SidebarResizer } from "./SidebarResizer";
import { StatusBar } from "./StatusBar";
import type { ShellContext } from "./shellContext";
import { TerminalPanel } from "./TerminalPanel";
import { ThemeTokens } from "./ThemeTokens";
import { TopBar } from "./TopBar";
import { applyTitlebar, nativeMobileWorkspace, useTitlebar } from "./titlebar";
import { WorkspacePanels } from "./WorkspacePanels";

/** A pane's open state, remembered in this browser; without storage it starts from `initial` each time. */
function useRemembered(
  key: string,
  initial: () => boolean,
): [boolean, (change: boolean | ((open: boolean) => boolean)) => void] {
  const [open, setOpen] = useState(() => {
    try {
      const saved = localStorage.getItem(key);
      if (saved !== null) return saved === "true";
    } catch {
      // No storage: the default below.
    }
    return initial();
  });
  const update = useCallback(
    (change: boolean | ((open: boolean) => boolean)) =>
      setOpen((current) => {
        const next = typeof change === "function" ? change(current) : change;
        try {
          localStorage.setItem(key, String(next));
        } catch {
          // Not remembered.
        }
        return next;
      }),
    [key],
  );
  return [open, update];
}

/** The panel's width beside the screen (`w-96`) and the least the screen keeps next to it, in rem. */
const PANEL_REM = 24;
const MAIN_REM = 30;

/** Whether the panel fits beside the screen in `area`: the area leaves the screen at least 30rem next to it. */
export function fitsBeside(areaPx: number, remPx: number): boolean {
  return areaPx >= (PANEL_REM + MAIN_REM) * remPx;
}

/** No element: `useWidth` then follows the window. */
const WINDOW = { current: null };

const GO: Record<string, string> = {
  "go:today": "/",
  "go:heinzel": "/heinzel",
  "go:team": "/team",
  "go:plugins": "/plugins",
};

export function Shell() {
  useNativeContract();
  useVisualViewport();
  return (
    <AvatarThemeProvider>
      <Layout />
    </AvatarThemeProvider>
  );
}

function CloseNavigationOnOperation({ close }: { close: () => void }) {
  const { stage } = useOperationRun();
  useLayoutEffect(() => {
    if (stage !== "idle") close();
  }, [stage, close]);
  return null;
}

function Layout() {
  const config = useConfig();
  const audioVisualizer = config.data?.settings.find(
    (setting) => setting.section === "system.ui" && setting.key === "audio_visualizer",
  );
  const showAudioVisualizer = (audioVisualizer?.value ?? audioVisualizer?.default) === true;
  // Hold the rail's column until the setting is known: a late rail narrows the screen and moves a chat beside it below.
  const audioRail = showAudioVisualizer || config.isPending;
  const [mobile] = useState(nativeMobileWorkspace);
  const touch = useMedia("(pointer: coarse)");
  const touchPane = mobile || touch;
  // In a narrow window the navigation is a rail, so the screen keeps its room.
  const [navOpen, setNavOpen] = useNavigationOpen(mobile);
  // The desktop app's integrated title bar (macOS): its insets become CSS variables; a browser gets 0.
  const titlebar = useTitlebar();
  useLayoutEffect(
    () => applyTitlebar(document.documentElement, titlebar.bar, titlebar.fullscreen, navOpen),
    [titlebar.bar, titlebar.fullscreen, navOpen],
  );
  const [chatOpen, setChatOpen] = useRemembered("hz.chat.open", () => true);
  const browserEnabled = desktopBrowserAvailable();
  const [browserOpen, setBrowserOpen] = useState(false);
  const browserStartup = useRef(false);
  const browserAgents = useBrowserAgents();
  const [terminalOpen, setTerminalOpen] = useState(false);
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [terminalFull, setTerminalFull] = useState(false);
  const [activePanel, setActivePanel] = useState(() => (window.innerWidth < 1024 ? "page" : "chat"));
  const views = useViews();
  const panelViews = useMemo(() => (views.data ?? []).filter((view) => view.slot === "panel"), [views.data]);
  const [retainedViews, setRetainedViews] = useState<string[]>([]);
  // A folded desktop chat hides the footer. Touch layouts keep it, so rotating must not switch panes.
  // A phone also fires resize for the browser's toolbars and keyboard, at the same width; those change nothing here.
  useEffect(() => {
    if (touchPane) return;
    let width = window.innerWidth;
    const fold = () => {
      const narrower = window.innerWidth < width;
      width = window.innerWidth;
      if (narrower && width < 1024) {
        if (document.activeElement?.closest("footer")) setActivePanel("page");
      }
    };
    window.addEventListener("resize", fold);
    return () => window.removeEventListener("resize", fold);
  }, [touchPane]);
  const [searchOpen, setSearchOpen] = useState(false);
  useNoticeStream();
  usePushRegistration();
  // Home is where the chat is (ADR 0045): going there opens it, beside Today or below it.
  const location = useLocation();
  const home = location.pathname === "/";
  useEffect(() => {
    if (home) setChatOpen(true);
  }, [home, setChatOpen]);
  const area = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const mainContent = useRef<HTMLElement>(null);
  const pageContent = useRef<HTMLDivElement>(null);
  const workspace = useRef<HTMLDivElement>(null);
  const column = useRef<HTMLElement>(null);
  const pageScroll = useRef<(() => void) | null>(null);
  // Stops keeping the panel just scrolled to in view while the page above it loads (lib/panelFollow).
  const panelFollow = useRef<(() => void) | null>(null);
  const stopFollow = useCallback(() => {
    panelFollow.current?.();
    panelFollow.current = null;
  }, []);
  const [scrollTarget, setScrollTarget] = useState<{ id: string } | null>(null);
  const [pageHold, setPageHold] = useState<number | null>(null);
  const requestScroll = useCallback((id: string) => setScrollTarget({ id }), []);
  useEffect(
    () => () => {
      pageScroll.current?.();
      stopFollow();
    },
    [stopFollow],
  );
  // Keep a focused composer visible when a phone's on-screen keyboard resizes the visual viewport.
  useEffect(() => {
    let frame: number | null = null;
    const keepEditorVisible = () => {
      const active = document.activeElement;
      if (
        !(active instanceof HTMLElement) ||
        !active.matches('input, textarea, [contenteditable="true"]') ||
        !active.closest('[data-placement="below"]')
      )
        return;
      if (frame !== null) cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        frame = null;
        if (document.activeElement === active) active.scrollIntoView({ block: "nearest", inline: "nearest" });
      });
    };
    window.addEventListener("resize", keepEditorVisible);
    window.visualViewport?.addEventListener("resize", keepEditorVisible);
    return () => {
      window.removeEventListener("resize", keepEditorVisible);
      window.visualViewport?.removeEventListener("resize", keepEditorVisible);
      if (frame !== null) cancelAnimationFrame(frame);
    };
  }, []);
  const rem = Number.parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
  const areaWidth = useWidth(area);
  const [sidebarWidth, setSidebarWidth] = useState(readSidebarWidth);
  const windowWidth = useWidth(WINDOW);
  // Window width covers phone rotation and iPad multitasking without reacting to the keyboard.
  // On a phone the page takes the whole width, in every browser as in the iPhone app: no rail, the navigation in the
  // bottom bar and its drawer (6p5cv).
  const phone = windowWidth > 0 && windowWidth < PHONE_WIDTH;
  const barButton = useBarButton();
  const compact = phone || (mobile && windowWidth < 960);
  // A phone browser has no width to spare for the visualiser rail either: it moves into the top bar (8h41).
  const audioInBar = compact || windowWidth < 640;
  const youtubeDock = useYoutubeDock();
  const youtubeDrawer = useYoutubeDrawer();
  // A 356px frame fits YouTube's 200px minimum height at 16:9. The sidebar border takes one more pixel.
  const wideNavigation = !mobile && navOpen && youtubeDock && windowWidth >= 640;
  const navigation = useNavigationWidth({
    rem,
    room: windowWidth - (audioRail && !audioInBar ? 2.75 * rem : 0),
    beside: (PANEL_REM + MAIN_REM) * rem,
    player: wideNavigation,
    fixedRow: titlebar.bar !== null,
  });
  const beside = !compact && fitsBeside(areaWidth, rem);
  const navDrawer = useRef<HTMLDialogElement>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  // A modal drawer makes the player in document.body inert and covers it. Holding a docked player, the drawer opens
  // non-modal, and the shell supplies the backdrop, Escape and the inert workspace itself.
  const [inlineDrawer, setInlineDrawer] = useState(false);
  const openNavigation = useCallback(() => {
    const dialog = navDrawer.current;
    if (!dialog || dialog.open) return;
    const inline = drawerHostsPlayer();
    setInlineDrawer(inline);
    if (inline) dialog.show();
    else dialog.showModal();
    setDrawerOpen(true);
  }, []);
  // A pick in the open drawer brings the player: a modal drawer would cover it, so it goes on non-modal.
  const hostsPlayer = useDrawerHostsPlayer();
  useEffect(() => {
    const dialog = navDrawer.current;
    if (!hostsPlayer || inlineDrawer || !drawerOpen || !dialog?.open) return;
    const focused = document.activeElement;
    dialog.close();
    dialog.show();
    if (focused instanceof HTMLElement && dialog.contains(focused)) focused.focus({ preventScroll: true });
    setInlineDrawer(true);
    setDrawerOpen(true);
  }, [hostsPlayer, inlineDrawer, drawerOpen]);
  const closeNavigation = useCallback(() => {
    navDrawer.current?.close();
    setDrawerOpen(false);
  }, []);
  // Inside a modal drawer overlays must be its children; beside a non-modal one they must stack over the player.
  const navigationOverlays = useCallback(
    () => (inlineDrawer ? document.body : (navDrawer.current ?? document.body)),
    [inlineDrawer],
  );
  // A docked player lies beside the drawer, not in it, and would stay behind: that one is closed by its buttons.
  useEffect(() => {
    const drawer = navDrawer.current;
    return drawer && drawerOpen && !inlineDrawer ? pullAway(drawer, closeNavigation) : undefined;
  }, [drawerOpen, inlineDrawer, closeNavigation]);
  useEffect(() => {
    const request = (event: Event) => {
      if ((event as CustomEvent<boolean>).detail) openNavigation();
      else closeNavigation();
    };
    window.addEventListener(DRAWER_EVENT, request);
    return () => window.removeEventListener(DRAWER_EVENT, request);
  }, [openNavigation, closeNavigation]);
  const inlineOpen = drawerOpen && inlineDrawer;
  usePaneFocus({ open: inlineOpen, pane: navDrawer, onClose: closeNavigation, into: "none" });
  useEffect(() => {
    if (!compact) closeNavigation();
  }, [compact, closeNavigation]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: dismiss on each router navigation
  useEffect(() => {
    closeNavigation();
  }, [location.key, closeNavigation]);
  const audioCompactSlot = useRef<HTMLDivElement>(null);
  const audioRailSlot = useRef<HTMLElement>(null);
  const [audioHost] = useState(() => document.createElement("div"));
  const audioSlot = useCallback(
    (element: HTMLDivElement | null) => {
      audioCompactSlot.current = element;
      if (element && audioHost.parentElement !== element) element.appendChild(audioHost);
    },
    [audioHost],
  );
  useLayoutEffect(() => {
    if (!showAudioVisualizer) return;
    const slot = audioInBar ? audioCompactSlot.current : audioRailSlot.current;
    if (slot && audioHost.parentElement !== slot) slot.appendChild(audioHost);
    audioHost.className = "h-full";
  }, [audioInBar, showAudioVisualizer, audioHost]);
  useLayoutEffect(() => () => audioHost.remove(), [audioHost]);
  const insideShown = useInsideShown();
  const besideHeader = useRef<HTMLDivElement>(null);
  const belowHeader = useRef<HTMLDivElement>(null);
  const [headerHost] = useState(() => document.createElement("div"));
  useLayoutEffect(() => {
    const target = beside ? besideHeader.current : belowHeader.current;
    if (!target || headerHost.parentElement === target) return;
    const focused = headerHost.contains(document.activeElement) ? (document.activeElement as HTMLElement) : null;
    target.appendChild(headerHost);
    focused?.focus({ preventScroll: true });
  }, [beside, headerHost]);
  useLayoutEffect(() => () => headerHost.remove(), [headerHost]);
  // Settings is a dialog over the screen, open while the URL has `?settings=<section>`, so links can point into it.
  const [params, setParams] = useSearchParams();
  const durableChat = params.get("chat");
  useEffect(() => {
    if (durableChat && isDurableSession(durableChat)) {
      setChatOpen(true);
      setTerminalFull(false);
    }
  }, [durableChat, setChatOpen]);
  const settings = params.get("settings");
  const navigate = useNavigate();
  // About, Updates and Copy are handled where they live. Reveal the footer first if the terminal covers it.
  useEffect(
    () =>
      onMenuAction(["settings", "daemon", "changelog", "doctor", "updates"], (action) => {
        if (action === "doctor") navigate("/doctor");
        else if (action === "updates") setTerminalFull(false);
        else
          setParams((current) => {
            const next = new URLSearchParams(current);
            if (action === "changelog") next.set("panel", "changelog");
            else next.set("settings", action === "daemon" ? "daemon" : "");
            return next;
          });
      }),
    [navigate, setParams],
  );
  const requestedView = panelViews.find((view) => view.id === params.get("panel"));
  const viewOpen = Boolean(requestedView);
  const requestedId = requestedView?.id;
  useEffect(() => {
    if (requestedId) {
      setRetainedViews((current) => (current.includes(requestedId) ? current : [...current, requestedId]));
      setActivePanel(requestedId);
    }
  }, [requestedId]);
  const selectedPanel =
    requestedId ??
    (activePanel === "browser" && browserOpen && browserEnabled
      ? "browser"
      : activePanel === "page" && !beside
        ? "page"
        : activePanel === "chat" && chatOpen
          ? "chat"
          : activePanel === "calendar" && calendarOpen
            ? "calendar"
            : activePanel === "terminal" && terminalOpen
              ? "terminal"
              : retainedViews.includes(activePanel) && panelViews.some((view) => view.id === activePanel)
                ? activePanel
                : chatOpen
                  ? "chat"
                  : terminalOpen
                    ? "terminal"
                    : !beside
                      ? "page"
                      : "chat");
  const route = location.pathname;
  const previousRoute = useRef(route);
  useEffect(() => {
    // From one Heinzel's chat to the next the page goes along behind it, and the chat stays in front.
    const front = (location.state as { front?: string } | null)?.front;
    if (previousRoute.current !== route && !beside && front !== "chat") setActivePanel("page");
    previousRoute.current = route;
  }, [route, beside, location.state]);
  // A page opens at its top: the scroll containers outlive the route, so Today's offset would carry into a card's page.
  // A layout effect, so it precedes a page's own scroll to a part of itself and the scroll to a workspace panel.
  // biome-ignore lint/correctness/useExhaustiveDependencies: the route is what triggers it
  useLayoutEffect(() => {
    pageTop.current = 0;
    for (const box of [scroller.current, mainContent.current]) if (box) box.scrollTop = 0;
  }, [route]);
  const full = terminalOpen && terminalFull && selectedPanel === "terminal";
  // A chat below the page has its own header and keeps the shared footer.
  const chatAlone = !beside && selectedPanel === "chat";
  const flowingWorkspace = !beside && !full && !chatAlone;
  const sidebarLimit = sidebarMax(windowWidth, areaWidth);
  const sidebarShown = clampSidebar(sidebarWidth, windowWidth, areaWidth);
  // From left to right: the page, the chat, and small at its right what is inside the Heinzel. The page gets narrower
  // for it, and steps aside where it would keep less than its least, and for a finger always.
  const pageWidth = areaWidth - sidebarShown;
  const panel = beside || areaWidth >= CHAT_LEAST + INSIDE ? "right" : "sheet";
  // Large, it has the page's place, and there is no second one at the chat.
  const inPage = useSlot("page")?.sessionId ?? null;
  const pageSeen = !chatAlone && !full;
  const large = pageSeen ? inPage : null;
  const chatSeen = chatOpen && selectedPanel === "chat" && (beside || chatAlone);
  const insideRoom = beside && insideShown && large === null && selectedPanel === "chat" ? INSIDE : 0;
  const pageGone = insideRoom > 0 && (touch || pageWidth - INSIDE < CONTENT_MIN);
  // Keep the footer out of the inert page when a panel takes its place on a touch screen.
  const footerInPage = beside && !(touchPane && (pageGone || full));
  const besideFooter = useRef<HTMLDivElement>(null);
  const belowFooter = useRef<HTMLDivElement>(null);
  const [footerHost] = useState(() => document.createElement("div"));
  useLayoutEffect(() => {
    const target = footerInPage ? besideFooter.current : belowFooter.current;
    if (!target || footerHost.parentElement === target) return;
    const focused = footerHost.contains(document.activeElement) ? (document.activeElement as HTMLElement) : null;
    target.appendChild(footerHost);
    focused?.focus({ preventScroll: true });
  }, [footerInPage, footerHost]);
  useLayoutEffect(() => () => footerHost.remove(), [footerHost]);
  // Panel and full-screen changes can reveal the same footer at a new capacity without a viewport resize.
  // biome-ignore lint/correctness/useExhaustiveDependencies: each layout change requires a fresh footer measurement
  useLayoutEffect(() => {
    window.dispatchEvent(new Event(FOOTER_RELOCATED));
  }, [footerInPage, selectedPanel, terminalFull]);
  // Pulled wider beside the small view, the chat leaves the page its least all the same.
  const chatLimit =
    insideRoom > 0 && !pageGone ? Math.min(sidebarLimit, areaWidth - INSIDE - CONTENT_MIN) : sidebarLimit;
  const [menuHost, setMenuHost] = useState<HTMLSpanElement | null>(null);
  const chatPlace = useMemo<ChatPlace>(
    () => ({
      back: chatAlone ? () => setActivePanel("page") : undefined,
      navigation:
        chatAlone && compact && touchPane ? (
          phone ? (
            <span className="shrink-0" ref={setMenuHost} />
          ) : (
            <NavigationButton open={openNavigation} />
          )
        ) : undefined,
      panel,
      width: INSIDE,
      large,
    }),
    [chatAlone, touchPane, compact, phone, openNavigation, panel, large],
  );
  // Whoever goes to another page wants to see it, unless they have just put the view beside the chat.
  const insideOver = useRef(false);
  insideOver.current = pageGone && (location.state as { inside?: string } | null)?.inside !== "beside";
  // biome-ignore lint/correctness/useExhaustiveDependencies: the route is what triggers it
  useLayoutEffect(() => {
    if (insideOver.current) setInside(false);
  }, [route]);
  // What comes by itself, such as an update that is about to begin, never covers what one writes or reads in the chat.
  useLayoutEffect(() => {
    const page = beside ? mainContent.current : scroller.current;
    if (pageSeen && !pageGone && page) placeNotices({ box: page, at: "page" });
    else if ((chatAlone || pageGone) && workspace.current) placeNotices({ box: workspace.current, at: "chat" });
    else placeNotices(null);
    return () => placeNotices(null);
  }, [beside, pageSeen, pageGone, chatAlone]);
  const pageTop = useRef(0);
  useLayoutEffect(() => {
    if (!chatAlone) return;
    const box = scroller.current;
    return () => {
      if (box) box.scrollTop = pageTop.current;
    };
  }, [chatAlone]);
  const workspaceShown =
    chatOpen ||
    terminalOpen ||
    (browserEnabled && browserOpen) ||
    calendarOpen ||
    viewOpen ||
    retainedViews.some((id) => panelViews.some((view) => view.id === id));
  usePulledPanels({
    workspace,
    scroller,
    column,
    place: full || !workspaceShown ? null : beside ? "beside" : "below",
    navOpen: compact ? null : navOpen,
    onNavigation: (open) => setNavOpen(() => open),
    onCloseChat: () => setChatOpen(false),
    onPanel: (wanted) => setActivePanel(wanted ? "chat" : "page"),
  });
  useLayoutEffect(() => {
    if (!flowingWorkspace || !workspaceShown || !scroller.current || !pageContent.current || !workspace.current) return;
    // With Page selected, protect only the press that opens a workspace tab.
    return anchorWorkspace(scroller.current, pageContent.current, workspace.current, selectedPanel === "page");
  }, [flowingWorkspace, workspaceShown, selectedPanel]);
  // A pressed page control stays under the pointer when the page above it loads late: the page scrolls in the shared
  // scroller below the header, or in its own column beside the workspace.
  useLayoutEffect(() => {
    if (full) return;
    const box = flowingWorkspace ? scroller.current : mainContent.current;
    const region = flowingWorkspace ? pageContent.current : mainContent.current;
    if (!box || !region) return;
    return anchorPress(box, region);
  }, [flowingWorkspace, full]);
  // After typing the page stands where it stood before the keyboard came. Another page or panel starts anew.
  // biome-ignore lint/correctness/useExhaustiveDependencies: the route replaces the page inside the same boxes
  useLayoutEffect(() => {
    if (full) return;
    if (!flowingWorkspace) return mainContent.current ? keepPlace(mainContent.current) : undefined;
    if (!scroller.current) return;
    const page = pageContent.current;
    const panel = selectedPanel === "page" ? null : workspace.current;
    return keepPlace(scroller.current, page && panel ? { page, panel } : undefined);
  }, [flowingWorkspace, full, workspaceShown, selectedPanel, route]);
  // An explicit navigation to the view can repeat the same URL, and should still bring it into view.
  const previousLocation = useRef(location);
  const ownNavigation = useRef<{ path: string; search: string } | null>(null);
  useEffect(() => {
    const previous = previousLocation.current;
    previousLocation.current = location;
    const changed = previous.key !== location.key;
    const own =
      changed &&
      ownNavigation.current?.path === location.pathname &&
      ownNavigation.current.search === location.search.replace(/^\?/, "");
    if (changed) ownNavigation.current = null;
    // Picking the current page in the drawer also brings it out from behind a full-screen panel.
    if (changed && drawerOpen && !own && !requestedId && !beside && location.pathname === previous.pathname)
      setActivePanel("page");
    if (beside || (changed && !own)) {
      pageScroll.current?.();
      stopFollow();
      setScrollTarget(null);
      setPageHold(null);
    }
    if (
      !beside &&
      viewOpen &&
      changed &&
      !own &&
      (previous.pathname !== location.pathname ||
        previous.search === location.search ||
        new URLSearchParams(previous.search).get("panel") !== requestedId)
    ) {
      pageScroll.current?.();
      requestScroll(requestedId ?? "page");
    }
  }, [beside, drawerOpen, viewOpen, location, requestScroll, requestedId, stopFollow]);
  // A link to one conversation (?chat=) on a narrow screen opens its Chat tab instead of leaving the person on the page.
  // Declared after the navigation effect above, which drops any scroll request when the address changes.
  const chatParam = params.get("chat");
  // A chat that only got its address, for it was made a moment ago, brings nobody back who has left it since.
  const quietly = useRef(false);
  quietly.current = isQuiet(location.state) && (location.state as { front?: string }).front !== "chat";
  useEffect(() => {
    if (!chatParam || window.innerWidth >= 1024 || quietly.current) return;
    setActivePanel("chat");
    // The workspace sits below the page there: bring the conversation into view, as choosing its tab does.
    requestScroll("chat");
  }, [chatParam, requestScroll]);
  // The new Heinzel's draft (`?create=1`) is on the page: below the workspace it opens the Page tab, also when only the
  // query changed (the switcher on /heinzel). Declared after the conversation link above, which it overrides.
  const createDraft = params.has("create");
  useEffect(() => {
    if (!createDraft || beside) return;
    setActivePanel("page");
    requestScroll("page");
  }, [createDraft, beside, requestScroll]);

  useLayoutEffect(() => {
    if (!scrollTarget) return;
    if (beside || full || chatAlone) {
      stopFollow();
      setScrollTarget(null);
      setPageHold(null);
      return;
    }
    if (scrollTarget.id !== "page" && selectedPanel !== scrollTarget.id) return;
    const box = scroller.current;
    const panel = workspace.current;
    if (!box || (scrollTarget.id !== "page" && !panel)) return;
    const frame = requestAnimationFrame(() => {
      const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      if (scrollTarget.id === "page" && pageHold !== null && !reduced && box.scrollTop > 1 && box.scrollTo) {
        let timer = 0;
        const cleanup = () => {
          box.removeEventListener("scrollend", onScrollEnd);
          window.clearTimeout(timer);
          pageScroll.current = null;
        };
        const finish = () => {
          cleanup();
          setPageHold(null);
        };
        const onScrollEnd = () => {
          if (box.scrollTop <= 1) finish();
        };
        pageScroll.current = () => {
          cleanup();
          setPageHold(null);
          box.scrollTo({ top: box.scrollTop, behavior: "instant" });
        };
        box.addEventListener("scrollend", onScrollEnd);
        timer = window.setTimeout(finish, 1200);
      } else if (pageHold !== null) setPageHold(null);
      const behavior = reduced ? "auto" : "smooth";
      stopFollow();
      box.scrollTo?.({ top: scrollTarget.id === "page" ? 0 : (panel?.offsetTop ?? 0), behavior });
      // The page above can still be loading (Doctor's process activity): keep the chosen panel's top in view.
      if (scrollTarget.id !== "page" && panel && pageContent.current)
        panelFollow.current = followPanel(box, pageContent.current, panel, behavior);
      setScrollTarget(null);
    });
    return () => cancelAnimationFrame(frame);
  }, [beside, full, chatAlone, pageHold, scrollTarget, selectedPanel, stopFollow]);

  const hasChatLink = params.has("chat") || params.has("chat-context");
  const selectPanel = useCallback(
    (id: string, newChat = false) => {
      pageScroll.current?.();
      stopFollow();
      setScrollTarget(null);
      // Preserve the old panel height while Page scrolls up so selecting its tab cannot clamp the scroll instantly.
      const hold =
        id === "page" &&
        !beside &&
        !full &&
        selectedPanel !== "page" &&
        (scroller.current?.scrollTop ?? 0) > 1 &&
        !window.matchMedia("(prefers-reduced-motion: reduce)").matches
          ? (workspace.current?.getBoundingClientRect().height ?? null)
          : null;
      setPageHold(hold);
      setActivePanel(id);
      setTerminalFull(false);
      // A no-op navigation can overwrite a conversation selected before this router render has committed.
      const clearLink = newChat && hasChatLink;
      if (clearLink || requestedId || panelViews.some((view) => view.id === id)) {
        setParams((current) => {
          const next = new URLSearchParams(current);
          if (clearLink) {
            clearChatLink(next);
            next.delete("chat-context");
          }
          if (panelViews.some((view) => view.id === id)) next.set("panel", id);
          else if (panelViews.some((view) => view.id === next.get("panel"))) next.delete("panel");
          ownNavigation.current = { path: location.pathname, search: next.toString() };
          return next;
        });
      }
      if (!beside) requestScroll(id);
    },
    [
      beside,
      full,
      hasChatLink,
      location.pathname,
      requestScroll,
      requestedId,
      selectedPanel,
      setParams,
      panelViews,
      stopFollow,
    ],
  );
  const closeView = (id: string) => {
    pageScroll.current?.();
    setRetainedViews((current) => current.filter((entry) => entry !== id));
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.delete("panel");
      return next;
    });
  };
  // Commands select the terminal without discarding the other open workspace panels.
  useEffect(() => {
    const open = () => {
      setChatOpen(true);
      setTerminalOpen(true);
      selectPanel("terminal");
    };
    const openChat = (event: Event) => {
      setChatOpen(true);
      selectPanel("chat", event.type === OPEN_NEW_CHAT);
    };
    window.addEventListener(OPEN_TERMINAL, open);
    window.addEventListener(OPEN_CHAT, openChat);
    window.addEventListener(OPEN_NEW_CHAT, openChat);
    // The menu's New Chat opens the chat on the default Heinzel (every chat is with a Heinzel, ADR 0157) and puts the
    // cursor in its composer, or in the first start's name field.
    const stopNewChat = onMenuAction(["new-chat"], () => {
      window.dispatchEvent(new Event(OPEN_NEW_CHAT));
      requestComposerFocus();
    });
    return () => {
      stopNewChat();
      window.removeEventListener(OPEN_TERMINAL, open);
      window.removeEventListener(OPEN_CHAT, openChat);
      window.removeEventListener(OPEN_NEW_CHAT, openChat);
    };
  }, [setChatOpen, selectPanel]);
  const setSettings = (section: string | null) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (section === null) {
        next.delete("settings");
        next.delete("connect"); // the field for another connector, open on that page
        next.delete("calendarIntent");
        next.delete("q");
      } else next.set("settings", section);
      return next;
    });
  useEffect(() => {
    const open = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setSearchOpen(true);
      }
      if ((event.metaKey || event.ctrlKey) && event.key === ",") {
        event.preventDefault();
        setParams((current) => new URLSearchParams([...current, ["settings", ""]]));
      }
    };
    window.addEventListener("keydown", open);
    return () => window.removeEventListener("keydown", open);
  }, [setParams]);
  const toggleChat = (canClose: boolean) => {
    if (canClose && chatOpen && selectedPanel === "chat") setChatOpen(false);
    else {
      setChatOpen(true);
      selectPanel("chat");
    }
  };
  const toggleBrowser = (canClose: boolean) => {
    if (canClose && browserOpen && selectedPanel === "browser") setBrowserOpen(false);
    else {
      setBrowserOpen(true);
      selectPanel("browser");
    }
  };
  // An agent's commit waits at most two minutes: the card comes to the person, not the other way round.
  useCommitAttention(browserAgents.waiting, browserEnabled && browserOpen && selectedPanel === "browser", () => {
    setBrowserOpen(true);
    selectPanel("browser");
  });
  const toggleTerminal = (canClose: boolean) => {
    if (canClose && terminalOpen && selectedPanel === "terminal") {
      setTerminalOpen(false);
      setTerminalFull(false);
    } else {
      setTerminalOpen(true);
      selectPanel("terminal");
    }
  };
  // View menu toggles can close panels in either layout. The narrow top bar navigates to them.
  const openCalendar = () => {
    setCalendarOpen(true);
    selectPanel("calendar");
  };
  const menu = useRef({ toggleChat, toggleBrowser, toggleTerminal, browserEnabled, openCalendar });
  menu.current = { toggleChat, toggleBrowser, toggleTerminal, browserEnabled, openCalendar };
  useEffect(
    () =>
      onMenuAction(
        [
          "search",
          "sidebar",
          "terminal",
          "browser",
          "browser-show",
          "chat",
          "notifications",
          "help",
          "calendar",
          ...Object.keys(GO),
        ] as MenuAction[],
        (action) => {
          if (action === "search") setSearchOpen(true);
          else if (action === "sidebar") setNavOpen((open) => !open);
          else if (action === "terminal") menu.current.toggleTerminal(true);
          // The Mac menu bar panel's Open calendar.
          else if (action === "calendar") menu.current.openCalendar();
          else if (action === "browser-show") {
            // A link opened a tab: show the panel without toggling it shut.
            if (menu.current.browserEnabled) menu.current.toggleBrowser(false);
          } else if (action === "browser") {
            if (menu.current.browserEnabled) menu.current.toggleBrowser(true);
          } else if (action === "chat") menu.current.toggleChat(true);
          else if (action === "notifications" || action === "help")
            setParams((current) => {
              const next = new URLSearchParams(current);
              next.set("panel", action);
              return next;
            });
          else navigate(GO[action] ?? "/");
        },
      ),
    [navigate, setNavOpen, setParams],
  );
  // After what offered it (the search, a menu, the drawer) has closed: the picker lies over what is then on screen.
  useEffect(
    () =>
      onMenuAction(["suggest"], (_, event) => {
        // The Mac app's Help menu asks too. Only once it is switched off here does the app open the public issues.
        if (!pointOffered()) return;
        event.preventDefault();
        closeNavigation();
        window.setTimeout(startPointing);
      }),
    [closeNavigation],
  );
  const openSearch = () => {
    closeNavigation();
    setSearchOpen(true);
  };
  const toggleNotifications = () => {
    closeNavigation();
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (next.get("panel") === "notifications") next.delete("panel");
      else next.set("panel", "notifications");
      return next;
    });
  };
  const sidebar = (
    <Sidebar
      collapsed={!compact && !navOpen}
      drawer={compact}
      phone={phone}
      width={windowWidth}
      titlebar={titlebar.bar !== null}
      onToggle={compact ? closeNavigation : () => setNavOpen((open) => !open)}
      onSearch={openSearch}
      onNotifications={toggleNotifications}
    />
  );
  return (
    <div
      data-testid="app-shell"
      style={{ "--nav-expanded-width": `${navigation.width}px` } as CSSProperties}
      className="relative box-border flex h-[min(100dvh,var(--hz-layout-height,100dvh))] overflow-clip pt-[var(--hz-safe-area-top,env(safe-area-inset-top,0px))] pr-[var(--hz-safe-area-right,env(safe-area-inset-right,0px))] pb-[var(--hz-safe-area-bottom,env(safe-area-inset-bottom,0px))] pl-[var(--hz-safe-area-left,env(safe-area-inset-left,0px))]"
    >
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-card focus:p-2"
      >
        {t("app.skip")}
      </a>
      {compact && inlineOpen && (
        <div
          aria-hidden
          data-drawer-backdrop=""
          className="fixed inset-0 z-[calc(var(--layer-popover)-3)] bg-black/35"
          onClick={closeNavigation}
        />
      )}
      {compact ? (
        <dialog
          ref={navDrawer}
          onClose={(event) => setDrawerOpen(event.currentTarget.open)}
          aria-label={t("nav.label")}
          data-inline={inlineDrawer || undefined}
          data-youtube={youtubeDrawer || undefined}
          className="mobile-navigation m-0 max-h-none max-w-none border-r border-border bg-sidebar p-0 text-foreground backdrop:bg-black/35"
          onPointerDown={(event) => {
            if (event.target !== event.currentTarget) return;
            const box = event.currentTarget.getBoundingClientRect();
            if (
              event.clientX < box.left ||
              event.clientX >= box.right ||
              event.clientY < box.top ||
              event.clientY >= box.bottom
            )
              closeNavigation();
          }}
        >
          <div className="flex h-full min-h-0 flex-col">
            <div className="min-h-0 flex-1">
              {drawerOpen && (
                <OverlayTarget value={navigationOverlays}>
                  <CloseNavigationOnOperation close={closeNavigation} />
                  {sidebar}
                </OverlayTarget>
              )}
            </div>
          </div>
        </dialog>
      ) : (
        <aside
          ref={column}
          aria-label={t("nav.label")}
          className={cn(
            "relative shrink-0 border-r border-border bg-sidebar transition-[width] duration-200 in-data-sidebar-resizing:transition-none",
            navOpen ? "w-(--nav-expanded-width)" : "w-14",
          )}
        >
          {sidebar}
          {navOpen && <SidebarResizer edge="right" label={t("nav.resize")} {...navigation} />}
        </aside>
      )}
      <div ref={area} inert={inlineOpen} className="workspace-area relative flex min-w-0 flex-1 flex-col">
        <NotPairedNotice />
        <div ref={belowHeader} hidden={beside || full || chatAlone} className="shrink-0" />
        <div
          ref={scroller}
          onScroll={() => {
            if (!chatAlone && scroller.current) pageTop.current = scroller.current.scrollTop;
          }}
          className={cn(
            // Vertical only: a child wider than the column must never let the whole workspace pan sideways on a phone.
            "workspace-scroll relative flex min-h-0 min-w-0 flex-1 overflow-x-clip overscroll-y-contain",
            beside ? "flex-row" : flowingWorkspace ? "flex-col overflow-y-auto" : "flex-col",
          )}
        >
          <div
            ref={pageContent}
            inert={full || chatAlone || pageGone}
            aria-hidden={full || chatAlone || pageGone || undefined}
            className={cn("flex min-w-0 flex-col", flowingWorkspace ? "min-h-full shrink-0" : "min-h-0 flex-1")}
          >
            <div ref={besideHeader} hidden={!beside} className="shrink-0" />
            <main
              ref={mainContent}
              id="content"
              inert={!beside && selectedPanel !== "page" && !flowingWorkspace}
              aria-hidden={!beside && selectedPanel !== "page" && !flowingWorkspace ? true : undefined}
              tabIndex={-1}
              // Focused by script (skip link, route change), never a control: no ring, which a click or hover left
              // as a stray outline. Real controls inside keep their focus-visible ring.
              data-focus-ring="parent"
              className={cn(
                "min-w-0 flex-1 overflow-x-clip outline-none bg-[linear-gradient(to_bottom,var(--color-main-tint),transparent_18rem),var(--theme-backdrop)]",
                !flowingWorkspace && "min-h-0 overflow-y-auto overscroll-y-contain",
              )}
            >
              <PageReads>
                <Outlet context={{ calendarOpen, openCalendar } satisfies ShellContext} />
              </PageReads>
            </main>
            <div ref={besideFooter} hidden={!footerInPage} className="shrink-0" />
          </div>
          {workspaceShown && (
            // One selected workspace panel; the same mounted contents move between desktop and phone layouts.
            <div
              ref={workspace}
              data-placement={beside ? "beside" : "below"}
              data-active={selectedPanel}
              data-chat-alone={chatAlone || undefined}
              style={{
                ...(pageHold !== null && selectedPanel === "page" ? { minHeight: pageHold } : undefined),
                // Where the page steps aside, it keeps its width below the chat.
                ...(beside && !full
                  ? pageGone
                    ? { width: areaWidth, marginLeft: -pageWidth }
                    : { width: sidebarShown + insideRoom }
                  : undefined),
              }}
              className={cn(
                "workspace-panel flex flex-col bg-background",
                flowingWorkspace && panelViews.some((view) => view.id === selectedPanel) ? "min-h-full" : "min-h-0",
                // The whole room: no strip of the page stays above what one works in.
                flowingWorkspace &&
                  ["browser", "chat", "terminal", "calendar"].includes(selectedPanel ?? "") &&
                  "h-full",
                full || chatAlone
                  ? "absolute inset-0"
                  : beside
                    ? "relative shrink-0 border-l border-border"
                    : selectedPanel === "page" || flowingWorkspace
                      ? "shrink-0 border-t border-border"
                      : "absolute inset-x-0 top-12 bottom-0 border-t border-border",
              )}
            >
              {beside && !full && !pageGone && (
                <SidebarResizer
                  width={sidebarShown}
                  max={chatLimit}
                  onChange={(next, final) => {
                    const clamped = Math.min(clampSidebar(next, window.innerWidth, areaWidth), chatLimit);
                    setSidebarWidth(clamped);
                    if (final) writeSidebarWidth(clamped);
                  }}
                />
              )}
              <WorkspacePanels
                navigation={full && compact && !phone ? <NavigationButton open={openNavigation} /> : undefined}
                flowing={flowingWorkspace}
                alone={chatAlone}
                active={selectedPanel}
                onSelect={selectPanel}
                panels={[
                  ...(!beside ? [{ id: "page", title: t("workspace.page"), content: null }] : []),
                  ...(chatOpen
                    ? [
                        {
                          id: "chat",
                          title: t("chat.title"),
                          content: (
                            <aside aria-label={t("chat.title")} className="h-full min-h-0">
                              <ChatPlaceContext value={chatPlace}>
                                <ChatPanel beside={beside} onCollapse={() => setChatOpen(false)} />
                              </ChatPlaceContext>
                            </aside>
                          ),
                        },
                      ]
                    : []),
                  ...(terminalOpen
                    ? [
                        {
                          id: "terminal",
                          title: t("terminal.title"),
                          content: (
                            <TerminalPanel
                              full={terminalFull}
                              onActivate={() => selectPanel("terminal")}
                              onToggleFull={() => setTerminalFull((value) => !value)}
                              onClose={() => {
                                setTerminalOpen(false);
                                setTerminalFull(false);
                              }}
                            />
                          ),
                        },
                      ]
                    : []),
                  ...(browserEnabled && browserOpen
                    ? [
                        {
                          id: "browser",
                          title: t("browser.title"),
                          content: (
                            <BrowserPanel
                              bookmarks
                              startup={browserStartup}
                              active={selectedPanel === "browser"}
                              onClose={() => setBrowserOpen(false)}
                              onSettings={() => setSettings("browser")}
                            />
                          ),
                        },
                      ]
                    : []),
                  ...(calendarOpen
                    ? [
                        {
                          id: "calendar",
                          title: "Calendar",
                          content: (
                            <CalendarPanel
                              onClose={() => {
                                setCalendarOpen(false);
                                setActivePanel(chatOpen ? "chat" : "page");
                              }}
                            />
                          ),
                        },
                      ]
                    : []),
                  ...panelViews
                    .filter((view) => view.id === requestedId || retainedViews.includes(view.id))
                    .map((view) => ({
                      id: view.id,
                      title: view.title,
                      icon: ownIcon(view.icon_src, undefined),
                      about: view.about,
                      scrollable: true,
                      content: (
                        <aside aria-label={view.title} className={flowingWorkspace ? "" : "h-full min-h-0"}>
                          <InstalledView
                            entry={view}
                            onClose={() => closeView(view.id)}
                            flowing={flowingWorkspace}
                            visible={selectedPanel === view.id || flowingWorkspace}
                          />
                        </aside>
                      ),
                    })),
                ]}
              />
            </div>
          )}
        </div>
        <div ref={belowFooter} hidden={footerInPage || (!touchPane && (full || chatAlone))} className="shrink-0" />
        {audioInBar && <VizStageSlot narrow />}
        {createPortal(
          <TopBar
            navigationMode={!beside}
            onOpenNavigation={compact ? openNavigation : undefined}
            navigationBelow={phone}
            tight={phone && tightTop(windowWidth, barButton)}
            audioSlot={audioInBar && showAudioVisualizer ? audioSlot : undefined}
            calendarOpen={calendarOpen && selectedPanel === "calendar"}
            onOpenCalendar={openCalendar}
            chatOpen={chatOpen && selectedPanel === "chat"}
            onToggleChat={() => toggleChat(beside)}
            browserOpen={browserOpen && selectedPanel === "browser"}
            onToggleBrowser={browserEnabled ? () => toggleBrowser(beside) : undefined}
            browserAgents={browserAgents.mark}
            terminalOpen={terminalOpen && selectedPanel === "terminal"}
            onToggleTerminal={() => toggleTerminal(beside)}
          />,
          headerHost,
        )}
        {createPortal(
          <PullSign page={mainContent} box={flowingWorkspace ? scroller : mainContent} alone={compact} />,
          headerHost,
        )}
        {/* Moving the mounted controls preserves their state when the side panel moves below. */}
        {createPortal(
          <StatusBar
            pageShortcut={!phone && compact && chatPlace.back ? <PageButton onPage={chatPlace.back} /> : undefined}
            touch={touchPane}
            onOpenCalendar={openCalendar}
            calendarOpen={calendarOpen && selectedPanel === "calendar"}
            navigation={
              phone ? (
                <PhoneNavigation
                  menuHost={chatAlone ? menuHost : null}
                  onPage={chatPlace.back}
                  width={windowWidth}
                  onOpenNavigation={openNavigation}
                  onSearch={openSearch}
                  onNotifications={toggleNotifications}
                />
              ) : undefined
            }
          />,
          footerHost,
        )}
      </div>
      {audioRail && !audioInBar && (
        <section
          ref={audioRailSlot}
          data-audio-rail=""
          aria-label={showAudioVisualizer ? "Audio visualizer" : undefined}
          className="min-h-0 w-11 shrink-0 self-stretch border-l border-border"
        />
      )}
      {showAudioVisualizer && createPortal(<AudioVisualizer compact={audioInBar} />, audioHost)}
      <InsideHost beside={beside} pageSeen={pageSeen} chatSeen={chatSeen} sheet={panel === "sheet"} />
      {params.get("panel") === "notifications" && (
        <NotificationPanel
          navOpen={!compact && navOpen}
          onClose={() =>
            setParams((current) => {
              const next = new URLSearchParams(current);
              next.delete("panel");
              return next;
            })
          }
        />
      )}
      {/* Marks the phone shell for the player: its visible dock slot is in the drawer, mounted only while open. */}
      {compact && <div ref={registerSlot} hidden data-sound-compact="true" />}
      <ThemeTokens />
      <ViewSlot slot="background" />
      <SoundEngine />
      <SearchPalette open={searchOpen} onOpenChange={setSearchOpen} />
      <AlertScreen />
      <Onboarding />
      <OperationDialog />
      <AboutDialog />
      <PointHost />
      {(params.get("panel") === "changelog" || params.get("panel") === "help") && (
        <InfoDialog
          panel={params.get("panel") as Panel}
          onClose={() =>
            setParams((current) => {
              const next = new URLSearchParams(current);
              next.delete("panel");
              return next;
            })
          }
        />
      )}
      {settings !== null && (
        <SettingsDialog
          section={settings || null}
          initialQuery={params.get("q") ?? ""}
          onSection={setSettings}
          onClose={() => setSettings(null)}
        />
      )}
    </div>
  );
}
