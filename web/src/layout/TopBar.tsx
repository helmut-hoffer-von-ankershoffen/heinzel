// The centre pane's header: the screen's title with a menu on the left, quick actions on the right.
import { useIsFetching, useQueryClient } from "@tanstack/react-query";
import { Calendar, Check, ChevronDown, Ellipsis, Globe, Link2, Menu, RefreshCw, SquareTerminal } from "lucide-react";
import { type KeyboardEvent as ReactKeyboardEvent, useEffect, useRef, useState } from "react";
import { matchPath, useLocation } from "react-router";
import { timedOut } from "@/api/deadline";
import { useHeinzelSessions, usePlayful } from "@/api/queries";
import { type About, AboutNumbers } from "@/components/AboutNumbers";
import { AnchoredPopover } from "@/components/AnchoredPopover";
import { HeaderActions, HeaderShortcut } from "@/components/Contributions";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { Button } from "@/components/ui/button";
import { MadeInBar } from "@/heinzel/made/MadeInBar";
import { titled } from "@/heinzel/skills/words";
import type { MessageKey } from "@/i18n";
import { t } from "@/i18n";
import { readAgain } from "@/lib/readAgain";
import { refreshIcon, refreshName, shownRead } from "@/lib/refreshFeedback";
import { refreshTooltip } from "@/lib/refreshTooltip";
import { cn } from "@/lib/utils";
import { useViews } from "@/plugins/Views";
import type { BrowserAgents } from "./browserAgents";
import { WorkspacesButton } from "./WorkspacesButton";

/** Each screen's title and the `hz` command that shows the same thing in a terminal. */
const screens: { path: string; title: MessageKey; command: string }[] = [
  { path: "/", title: "nav.home", command: "hz system info" },
  { path: "/settings", title: "nav.settings", command: "hz system config show" },
  { path: "/heinzel", title: "nav.heinzelmaennchen", command: "hz heinzel list" },
  { path: "/heinzel/week", title: "week.title", command: "hz heinzel coming" },
  { path: "/heinzel/skills", title: "skills.title", command: "hz heinzel skills" },
  { path: "/heinzel/notes", title: "nav.notes", command: "hz heinzel notes" },
  { path: "/heinzel/note/:id", title: "nav.notes", command: "hz heinzel notes" },
  { path: "/heinzel/topics", title: "topics.title", command: "hz heinzel topics" },
  { path: "/heinzel/topic/:topic", title: "topics.title", command: "hz heinzel topics" },
  { path: "/contracts", title: "nav.graph", command: "hz heinzel graph" },
  { path: "/graph", title: "nav.teamGraph", command: "hz graph" },
  { path: "/org", title: "nav.orgChart", command: "hz org show" },
  { path: "/team", title: "nav.team", command: "hz team show" },
  { path: "/inventory/types", title: "nav.assetTypes", command: "hz heinzel playbooks" },
  { path: "/inventory/assets", title: "nav.assets", command: "hz heinzel discover" },
  { path: "/doctor", title: "nav.doctor", command: "hz system doctor" },
  { path: "/doctor/activity", title: "processActivity.title", command: "hz system doctor activity" },
  { path: "/bookmarks", title: "bookmarks.title", command: "hz system bookmark list" },
  { path: "/profile", title: "nav.profile", command: "hz org show" },
];

/** `page`: the plain name where the title is that of the one thing on it ("Suggest a change" says where one was). */
function useScreen(): { title: string; command: string; page?: string; about?: About | null } {
  const { pathname } = useLocation();
  const views = useViews();
  const heinzel = matchPath("/heinzel/:id", pathname);
  const heinzels = useHeinzelSessions(heinzel !== null);
  const contract = matchPath("/contracts/:name", pathname);
  if (contract?.params.name) {
    const name = decodeURIComponent(contract.params.name);
    return { title: name, command: `hz heinzel show ${name}`, page: t("heinzel.contract") };
  }
  const skill = matchPath("/heinzel/skill/:name", pathname)?.params.name;
  if (skill) return { title: titled(skill), command: `hz heinzel skill ${skill}`, page: t("skills.title") };
  const screen = screens.find((s) => matchPath({ path: s.path, end: true }, pathname));
  if (screen) return { title: t(screen.title), command: screen.command };
  // A plugin's page is named by its own declaration.
  const page = views.data?.find((view) => view.slot === "page" && view.route === pathname);
  if (page) return { title: page.title, command: "hz --help", about: page.about };
  if (heinzel) {
    const name = heinzels.data?.sessions?.find((session) => session.session_id === heinzel.params.id)?.name;
    const page = t("nav.heinzelmaennchen");
    return { title: name ?? page, command: "hz heinzel sessions", page };
  }
  return { title: views.data ? t("notFound.title") : "", command: "hz --help" };
}

/**
 * "Heinzel Media: Drafts" and the menu's arrow behind it. Where the bar is too narrow for both names, the plugin's goes
 * whole and the page's stays: the row is as high as one line, takes the page's name first and lets what does not fit
 * wrap out of sight.
 */
function TitleWords({ title, compact }: { title: string; compact: boolean }) {
  const split = title.indexOf(": ") + 2;
  const plugin = split < 3 ? "" : title.slice(0, split);
  return (
    <span className="flex h-[1lh] min-w-0 flex-row-reverse flex-wrap content-start overflow-clip">
      {plugin && <span className="order-2 whitespace-pre">{plugin}</span>}
      <span className={cn("order-1 mr-auto flex max-w-full items-center", compact ? "gap-1" : "gap-1.5")}>
        <span className="truncate">{title.slice(plugin.length)}</span>
        <ChevronDown aria-hidden className={cn("size-4 shrink-0 text-icon", compact ? "size-3" : "max-sm:hidden")} />
      </span>
    </span>
  );
}

type Props = {
  chatOpen: boolean;
  onToggleChat: () => void;
  terminalOpen: boolean;
  onToggleTerminal: () => void;
  calendarOpen: boolean;
  onOpenCalendar: () => void;
  browserOpen?: boolean;
  onToggleBrowser?: () => void;
  /** An agent has a tab in the browser, or waits there for the person's answer; shown as a mark on the button. */
  browserAgents?: BrowserAgents;
  navigationMode?: boolean;
  onOpenNavigation?: () => void;
  /** The menu button stands in the bottom bar (a phone): its place here goes to the calendar. */
  navigationBelow?: boolean;
  /** Larger text on a phone: the calendar gives up its place to the title and is under More. */
  tight?: boolean;
  audioSlot?: (element: HTMLDivElement | null) => void;
};

export function TopBar({
  chatOpen,
  onToggleChat,
  terminalOpen,
  onToggleTerminal,
  calendarOpen,
  onOpenCalendar,
  browserOpen = false,
  onToggleBrowser,
  browserAgents = "none",
  navigationMode = false,
  onOpenNavigation,
  navigationBelow = false,
  tight = false,
  audioSlot,
}: Props) {
  const { title, command, page = title, about } = useScreen();
  const browserBase = browserOpen ? t("browser.close") : t("browser.open");
  const browserLabel =
    browserAgents === "none"
      ? browserBase
      : `${browserBase}: ${t(browserAgents === "waiting" ? "browser.agentsWaiting" : "browser.agentsActive")}`;
  const queries = useQueryClient();
  const playful = usePlayful();
  const compact = Boolean(onOpenNavigation);
  const screenTitle = compact ? title || t("top.screenActions") : title;
  const [menu, setMenu] = useState<"screen" | "tools" | null>(null);
  const [copied, setCopied] = useState<"command" | "link" | null>(null);
  const [refreshBaseline, setRefreshBaseline] = useState<Map<string, number> | null>(null);
  const screenRef = useRef<HTMLDivElement>(null);
  const toolsRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!menu) return;
    const anchor = menu === "screen" ? screenRef : toolsRef;
    const close = (event: MouseEvent) => {
      if (!anchor.current?.contains(event.target as Node)) setMenu(null);
    };
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [menu]);
  const closeTools = () => {
    setMenu(null);
    toolsRef.current?.querySelector("button")?.focus({ preventScroll: true });
  };
  const copy = async (what: "command" | "link") => {
    // The link never carries the session token: the fragment stays out of it.
    const text = what === "command" ? command : `${window.location.origin}${window.location.pathname}`;
    await navigator.clipboard.writeText(text);
    setCopied(what);
    setMenu((open) => (open === "screen" ? null : open));
    window.setTimeout(() => setCopied(null), 1500);
  };
  // Reload refetches every query the screen shows, without a page reload that would drop open panels and drafts.
  const fetching = useIsFetching({ predicate: shownRead }) > 0;
  const failures = fetching
    ? []
    : queries
        .getQueryCache()
        .findAll({ type: "active", predicate: shownRead })
        .filter(
          (query) =>
            query.state.status === "error" &&
            // A read that never got an answer counts from the start: the person watched it spin.
            (timedOut(query.state.error) ||
              (refreshBaseline
                ? query.state.errorUpdateCount > (refreshBaseline.get(query.queryHash) ?? 0)
                : query.state.dataUpdatedAt > 0)),
        );
  const refreshFailed = failures.length > 0;
  const views = useViews();
  const tooltip = refreshTooltip(
    fetching ? queries.getQueryCache().findAll({ fetchStatus: "fetching", predicate: shownRead }) : [],
    failures,
    views.data,
  );
  const refresh = () => {
    setMenu(null);
    setRefreshBaseline(
      new Map(
        queries
          .getQueryCache()
          .getAll()
          .map((query) => [query.queryHash, query.state.errorUpdateCount]),
      ),
    );
    void readAgain(queries, "menu");
  };
  const screenActions = (
    <>
      <MenuItem
        onSelect={() => copy("command")}
        icon={copied === "command" ? <Check aria-hidden /> : <SquareTerminal aria-hidden />}
      >
        <span className="min-w-0">
          {t("top.copyCommand")}
          <code className="block wrap-anywhere font-mono text-xs text-muted-foreground">{command}</code>
        </span>
      </MenuItem>
      <MenuItem onSelect={() => copy("link")} icon={<Link2 aria-hidden />}>
        {t("top.copyLink")}
      </MenuItem>
      {!compact && (
        <MenuItem
          onSelect={refresh}
          ariaLabel={refreshName(t("top.refresh"), fetching, refreshFailed)}
          icon={
            <RefreshCw
              aria-hidden
              className={cn(refreshIcon(fetching, refreshFailed), !fetching && refreshFailed && "text-bad!")}
            />
          }
        >
          {t("top.refresh")}
        </MenuItem>
      )}
    </>
  );
  return (
    // The sidebar's top line has the same height and hairline, so both run across the window as one.
    // Keep the screen title and the workspace tools on separate anchors at compact widths.
    <header className="workspace-topbar flex h-12 shrink-0 items-center gap-1 border-b-[0.5px] border-foreground/20 px-3 max-sm:px-2">
      {compact && !navigationBelow && (
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("nav.openMenu")}
          title={t("nav.openMenu")}
          aria-haspopup="dialog"
          className="size-11 shrink-0 rounded-full"
          onClick={(event) => {
            event.currentTarget.focus({ preventScroll: true });
            onOpenNavigation?.();
          }}
        >
          <Menu aria-hidden />
        </Button>
      )}
      <div ref={screenRef} data-page-name={page} className="relative min-w-0">
        <button
          type="button"
          onClick={() => setMenu((open) => (open === "screen" ? null : "screen"))}
          aria-label={screenTitle || undefined}
          title={t("top.pageMenu")}
          aria-haspopup="menu"
          aria-expanded={menu === "screen"}
          className={cn(
            "flex max-w-full items-center rounded-lg py-1 pr-3 pl-2 text-ui font-medium transition-colors hover:bg-accent/70 max-sm:px-1",
            compact && "min-h-11 font-semibold",
          )}
        >
          <TitleWords title={screenTitle} compact={compact} />
        </button>
        {menu === "screen" && (
          <AnchoredPopover
            anchor={screenRef}
            role="menu"
            aria-label={title ? `${t("top.thisPage")}: ${title}` : t("top.thisPage")}
            className="w-64"
            into="first"
            onClose={() => setMenu(null)}
            onKeyDown={moveMenuFocus}
          >
            {/* A title with an arrow looks like a choice of pages; the first line says that this is about one. */}
            <p aria-hidden className="px-2.5 pt-1.5 pb-1 text-xs text-muted-foreground">
              {t("top.thisPage")}
            </p>
            {screenActions}
          </AnchoredPopover>
        )}
      </div>
      <AboutNumbers key={title} about={about} />
      <div className="ml-auto flex items-center gap-0.5 text-icon max-sm:gap-0">
        <MadeInBar />
        {!compact && <HeaderActions />}
        <WorkspacesButton />
        {!compact && (
          <Button
            variant="ghost"
            size="icon"
            onClick={onToggleTerminal}
            aria-pressed={terminalOpen}
            aria-label={terminalOpen ? t(navigationMode ? "terminal.show" : "terminal.close") : t("terminal.open")}
            title={terminalOpen ? t(navigationMode ? "terminal.show" : "terminal.close") : t("terminal.open")}
            className={cn(terminalOpen && "bg-accent text-accent-foreground")}
          >
            <SquareTerminal aria-hidden />
          </Button>
        )}
        {onToggleBrowser && (
          <Button
            variant="ghost"
            size="icon"
            onClick={onToggleBrowser}
            aria-pressed={browserOpen}
            aria-label={browserLabel}
            title={browserLabel}
            className={cn(
              "relative",
              compact && "size-11 rounded-full",
              browserOpen && "bg-accent text-accent-foreground",
            )}
          >
            <Globe aria-hidden />
            {browserAgents !== "none" && (
              <span
                aria-hidden
                data-testid="browser-agents-mark"
                className={cn(
                  "absolute top-1 right-1 size-2 rounded-full",
                  browserAgents === "waiting" ? "bg-destructive" : "bg-primary",
                )}
              />
            )}
          </Button>
        )}
        {!compact && (
          <>
            <Button
              variant="ghost"
              size="icon"
              onClick={onOpenCalendar}
              aria-label="Open calendar"
              title="Open calendar"
              aria-pressed={calendarOpen}
            >
              <Calendar aria-hidden />
            </Button>
            {/* Reload stays the last action before the mascot. It spins while any refetch runs, also one in the background
            (never a heartbeat poll), and its tooltip then says what the spinning means. */}
            <Button
              variant="ghost"
              size="icon"
              onClick={refresh}
              aria-label={refreshName(t("top.refresh"), fetching, refreshFailed)}
              title={tooltip}
              aria-busy={fetching}
              // On a phone the page's title needs the room; Refresh is in the title's menu too, once there is a title.
              className={cn(title && "max-[479px]:hidden")}
            >
              <RefreshCw aria-hidden className={refreshIcon(fetching, refreshFailed)} />
            </Button>
          </>
        )}
        {compact && navigationBelow && !tight && (
          <Button
            variant="ghost"
            size="icon"
            onClick={onOpenCalendar}
            aria-label="Open calendar"
            title="Open calendar"
            aria-pressed={calendarOpen}
            className={cn("size-11 rounded-full", calendarOpen && "bg-accent text-accent-foreground")}
          >
            <Calendar aria-hidden />
          </Button>
        )}
        {/* The chat is a conversation with your Heinzelmännchen, so its button is a Heinzelmännchen head (not the sidebar's logo); open shows as a dot under it, never a background. */}
        <Button
          variant="ghost"
          size="icon"
          onClick={onToggleChat}
          aria-expanded={chatOpen}
          aria-pressed={chatOpen}
          aria-label={chatOpen ? t(navigationMode ? "chat.show" : "chat.collapse") : t("chat.expand")}
          title={chatOpen ? t(navigationMode ? "chat.show" : "chat.collapse") : t("chat.expand")}
          className={cn("relative hover:bg-transparent hover:opacity-70", compact && "size-11 rounded-full")}
        >
          <HeinzelAvatar view="head" age="young" shirt="teal" alive={playful} className="size-[1.4em] text-lg" />
          <span
            aria-hidden
            data-testid="chat-open-dot"
            className={cn(
              "absolute bottom-0.5 left-1/2 size-1 -translate-x-1/2 rounded-full bg-primary transition-opacity",
              chatOpen ? "opacity-100" : "opacity-0",
            )}
          />
        </Button>
        {audioSlot && (
          <div ref={audioSlot} className={cn("relative size-11 shrink-0", !compact && "max-[479px]:-ml-1")} />
        )}
        {compact && (
          <>
            <div ref={toolsRef}>
              <Button
                variant="ghost"
                size="icon"
                aria-label={t("top.more")}
                title={t("top.more")}
                aria-expanded={menu === "tools"}
                className="size-11 rounded-full"
                onClick={() => setMenu((open) => (open === "tools" ? null : "tools"))}
              >
                <Ellipsis aria-hidden />
              </Button>
              <HeaderActions
                menu={{
                  anchor: toolsRef,
                  open: menu === "tools",
                  onSelect: closeTools,
                  children: (
                    <>
                      <HeaderShortcut
                        icon={<SquareTerminal aria-hidden />}
                        aria-pressed={terminalOpen}
                        onClick={() => {
                          closeTools();
                          onToggleTerminal();
                        }}
                      >
                        {t(terminalOpen ? "terminal.show" : "terminal.open")}
                      </HeaderShortcut>
                      {(!navigationBelow || tight) && (
                        <HeaderShortcut
                          icon={<Calendar aria-hidden />}
                          aria-pressed={calendarOpen}
                          onClick={() => {
                            closeTools();
                            onOpenCalendar();
                          }}
                        >
                          Open calendar
                        </HeaderShortcut>
                      )}
                      <HeaderShortcut
                        icon={
                          <RefreshCw
                            aria-hidden
                            className={cn(
                              refreshIcon(fetching, refreshFailed),
                              !fetching && refreshFailed && "text-bad!",
                            )}
                          />
                        }
                        aria-busy={fetching}
                        aria-label={refreshName(t("top.refresh"), fetching, refreshFailed)}
                        title={tooltip}
                        onClick={() => {
                          closeTools();
                          refresh();
                        }}
                      >
                        {t("top.refresh")}
                      </HeaderShortcut>
                    </>
                  ),
                }}
              />
            </div>
          </>
        )}
      </div>
      <span className="sr-only" aria-live="polite">
        {copied && t("command.copied")}
      </span>
    </header>
  );
}

function MenuItem({
  onSelect,
  icon,
  children,
  ariaLabel,
}: {
  onSelect: () => void;
  icon: React.ReactNode;
  children: React.ReactNode;
  ariaLabel?: string;
}) {
  return (
    <button
      type="button"
      role="menuitem"
      aria-label={ariaLabel}
      onClick={onSelect}
      className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm min-h-11 transition-colors hover:bg-accent [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-icon"
    >
      {icon}
      {children}
    </button>
  );
}

function moveMenuFocus(event: ReactKeyboardEvent<HTMLDivElement>) {
  const items = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitem"]'));
  const current = items.indexOf(document.activeElement as HTMLButtonElement);
  let next: number;
  switch (event.key) {
    case "ArrowDown":
      next = (current + 1) % items.length;
      break;
    case "ArrowUp":
      next = current < 0 ? items.length - 1 : (current - 1 + items.length) % items.length;
      break;
    case "Home":
      next = 0;
      break;
    case "End":
      next = items.length - 1;
      break;
    default:
      return;
  }
  event.preventDefault();
  items[next]?.focus();
}
