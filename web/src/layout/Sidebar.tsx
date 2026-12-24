import { useOverlayTarget } from "@/lib/overlayTarget";
import { usePaneFocus } from "@/lib/paneFocus";
import { viewportBounds, watchViewport } from "@/lib/viewport";
// The left sidebar: home and search on top, the navigation tree in the middle, profile and settings at the bottom.
// Collapsed, it becomes a rail of icons with the same screens in the same order.

import {
  Bell,
  ChevronDown,
  CircleHelp,
  ExternalLink,
  FileClock,
  GraduationCap,
  Home,
  Info,
  ListChecks,
  type LucideIcon,
  Moon,
  MousePointerClick,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  Pause,
  Play,
  Search,
  Settings,
  Sparkles,
  Stethoscope,
  Sun,
  UserRound,
  X,
} from "lucide-react";
import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link, NavLink } from "react-router";
import { requestMenuAction } from "@/about/menu";
import { useConfig, useContracts, useExpert, usePlayful, useProfile, useSetExpert, useTeam } from "@/api/queries";
import { setVizStage } from "@/audio/viz/stage";
import { BookmarkNavigation } from "@/bookmarks/BookmarkNavigation";
import { StatusItems } from "@/components/Contributions";
import { CountBadge } from "@/components/CountBadge";
import { Button } from "@/components/ui/button";
import { POINT_KEY, POINT_KEYSHORTCUTS, POINT_WARM, SUGGESTIONS, usePointReady } from "@/features/point/entry";
import { t } from "@/i18n";
import { placePopover, popoverHeight } from "@/lib/placement";
import { cn } from "@/lib/utils";
import { ViewSlot } from "@/plugins/Views";
import { InstallApp } from "@/pwa/InstallApp";
import { registerDrawerSlot, registerSlot } from "@/sound/dock";
import { SoundButton, usePlayToggle } from "@/sound/SoundControls";
import { Branding } from "./Branding";
import { BellButton, useUnread } from "./NotificationCenter";
import { CONTRACTS_SECTION, contractPath, railItems, sections, visibleSections } from "./navigation";
import { navLink as link, NAV_LIST, RAIL_LIST, railLink } from "./navRows";
import { ProviderNavigation } from "./ProviderNavigation";
import { type PhoneBar, useBarButton, usePhoneBar } from "./phoneBar";
import { useDark, useSelectedTheme } from "./ThemeTokens";
import { useTheme } from "./theme";
import { nativeWorkspaces } from "./titlebar";

const topButton = ({ isActive }: { isActive: boolean }) =>
  cn(
    "flex size-9 items-center justify-center rounded-lg text-icon transition-colors hover:bg-accent/70 [&_svg]:size-(--icon) [&_svg]:stroke-[1.75]",
    isActive && "bg-accent text-accent-foreground",
  );

/** A line of the sidebar with a full-width hairline under it, like the account line's above it. */
const HAIRLINE_BELOW = "-mx-2 flex shrink-0 items-center gap-1 border-b-[0.5px] border-foreground/20 px-3";

type Props = {
  collapsed: boolean;
  drawer?: boolean;
  /**
   * The drawer of a phone: Today, Notifications and Search are in the bottom bar, and everything here is near it. What
   * the bar has no room for on a screen this wide (`width`), with larger text, stands here first.
   */
  phone?: boolean;
  width?: number;
  /** The desktop app draws no native title bar: the first line becomes its 44 px row, after the traffic lights. */
  titlebar?: boolean;
  onToggle: () => void;
  onSearch: () => void;
  onNotifications: () => void;
};

/** The desktop title bar row's segment over the sidebar: draggable, its controls not (index.css). */
const TITLEBAR_ROW =
  "-mx-2 flex h-(--titlebar-height) shrink-0 items-center gap-1 border-b-[0.5px] border-foreground/20";

export function Sidebar({
  collapsed,
  drawer = false,
  phone = false,
  width,
  titlebar = false,
  onToggle,
  onSearch,
  onNotifications,
}: Props) {
  return collapsed ? (
    <Rail titlebar={titlebar} onToggle={onToggle} onSearch={onSearch} onNotifications={onNotifications} />
  ) : (
    <Full
      drawer={drawer}
      phone={phone}
      width={width}
      titlebar={titlebar}
      onToggle={onToggle}
      onSearch={onSearch}
      onNotifications={onNotifications}
    />
  );
}

/** On a phone with larger text: what its bottom bar has no room for, by its name and first in the drawer. */
function OutOfBar({ bar, onSearch, onNotifications }: { bar: PhoneBar } & Pick<Props, "onSearch" | "onNotifications">) {
  const unread = useUnread();
  const sound = usePlayToggle();
  const pause = bar.sound ? null : sound;
  if (bar.today && bar.notifications && bar.search && !pause) return null;
  // The size again as a length: the shared button brings its own, and beside a colour `text-ui` does not replace it.
  const row = cn(link({ isActive: false }), "w-full justify-start gap-3 text-(length:--text-ui) font-normal");
  return (
    <ul className={NAV_LIST}>
      {/* First, because a sound that has to stop has to stop now. */}
      {pause && (
        <li>
          <Button type="button" variant="ghost" className={row} onClick={pause.act}>
            {pause.playing ? <Pause aria-hidden /> : <Play aria-hidden />}
            <span className="truncate">{pause.label}</span>
          </Button>
        </li>
      )}
      {!bar.today && (
        <li>
          <NavLink to="/" end className={link}>
            <Home aria-hidden />
            {t("nav.home")}
          </NavLink>
        </li>
      )}
      {!bar.notifications && (
        <li>
          <Button
            type="button"
            variant="ghost"
            className={row}
            onClick={onNotifications}
            aria-label={unread ? t("notify.openUnread", { count: unread }) : t("notify.open")}
          >
            <Bell aria-hidden />
            {t("notify.open")}
            <CountBadge count={unread} className="ml-auto" />
          </Button>
        </li>
      )}
      {!bar.search && (
        <li>
          <Button type="button" variant="ghost" className={row} onClick={onSearch}>
            <Search aria-hidden />
            {t("search.open")}
          </Button>
        </li>
      )}
    </ul>
  );
}

function Full({ drawer, phone, width = 0, titlebar, onToggle, onSearch, onNotifications }: Omit<Props, "collapsed">) {
  const bar = usePhoneBar(width);
  const button = useBarButton();
  // The account's row holds three buttons beside the name: with little room its role goes, then it takes two lines.
  const room = !phone || width >= 8 * button ? "all" : width >= 6.5 * button ? "name" : "lines";
  const contracts = useContracts();
  const expert = useExpert();
  const [folded, toggle] = useFolded();
  const listedSections = visibleSections(sections, expert.data).filter(
    // The contracts section stays for its entries; with no graph listed and no contract, there's nothing to show.
    (section) =>
      section.label !== CONTRACTS_SECTION ||
      section.items.length > 0 ||
      Boolean(contracts.data?.heinzelmaennchen.length),
  );
  const theme = useSelectedTheme();
  const dark = useDark();
  const settings = useConfig().data?.settings ?? [];
  const showTeamName =
    settings.find(({ section, key }) => section === "system.theme" && key === "show_team_name")?.value !== false;
  const configured = settings.find(({ section, key }) => section === "team" && key === "name")?.value;
  const configuredName = typeof configured === "string" ? configured.trim() : "";
  const checkout = settings.find(({ section, key }) => section === "team" && key === "checkout")?.value;
  const joinedName = useTeam(showTeamName && !configuredName && Boolean(checkout)).data?.name?.trim();
  const teamName = showTeamName ? configuredName || joinedName : undefined;
  // Older servers and the bundled Heinzel plugin don't declare this preference.
  const legacyHeinzel =
    theme?.name === "default" || (theme?.name === "heinzelmaennchen" && theme.plugin === "heinzel-theme");
  const showThemeBrand = theme && (theme.show_branding_bar ?? !legacyHeinzel);
  // The theme may ask for its square mark beside the team name. Decorative: the link is already named by the team.
  // The collapsed rail shows no name, and its own mark only once.
  const nameMark = theme?.mark_beside_team_name ? theme.logo?.mark : undefined;
  const brand = (teamName || showThemeBrand) && (
    <Link
      to="/"
      aria-label={teamName || t("nav.brand")}
      className="ml-0.5 flex min-w-0 items-center rounded-lg px-1 py-1 transition-colors hover:bg-accent/70"
    >
      {teamName ? (
        <>
          {/* The 24 px mark is centred on the navigation's icon column: its row's icons start 18 px in. */}
          <span className="flex min-w-0 items-center gap-2">
            {nameMark && (
              <img
                src={nameMark}
                alt=""
                data-testid="team-mark"
                className="ml-[calc((var(--icon)-1.5rem)/2)] size-6 shrink-0 object-contain"
              />
            )}
            <span className="truncate text-ui font-medium">{teamName}</span>
          </span>
        </>
      ) : (
        <Branding theme={theme} dark={dark} />
      )}
    </Link>
  );
  const toggleButton = (
    <Button
      variant="ghost"
      size="icon"
      onClick={onToggle}
      aria-expanded
      aria-label={t(drawer ? "op.close" : "nav.collapse")}
      title={t(drawer ? "op.close" : "nav.collapse")}
      className={cn(
        "relative shrink-0 text-icon",
        // The drawer's buttons are 44 px already; a larger invisible edge would stand out below the screen.
        !drawer && "before:absolute before:-inset-1 before:content-['']",
        !titlebar && !phone && brand && "ml-auto",
      )}
    >
      {drawer ? <X aria-hidden /> : <PanelLeftClose aria-hidden />}
    </Button>
  );
  return (
    <div className="flex h-full flex-col px-2">
      {!titlebar && brand && (
        <div className={cn(HAIRLINE_BELOW, "h-12")}>
          {brand}
          {!phone && toggleButton}
        </div>
      )}
      {!phone && (
        <div
          data-titlebar={titlebar ? true : undefined}
          className={
            titlebar
              ? cn(TITLEBAR_ROW, "pr-3 pl-[calc(var(--titlebar-inset-left)+0.25rem)]")
              : cn(HAIRLINE_BELOW, "h-12 justify-evenly")
          }
        >
          {titlebar && toggleButton}
          <NavLink to="/" end className={topButton} aria-label={t("nav.home")} title={t("nav.home")}>
            <Home aria-hidden />
          </NavLink>
          <BellButton onOpen={onNotifications} className={topButton({ isActive: false })} />
          <button
            type="button"
            onClick={onSearch}
            aria-keyshortcuts="Meta+K Control+K"
            aria-label={t("search.open")}
            title={`${t("search.open")} (⌘K)`}
            className={topButton({ isActive: false })}
          >
            <Search aria-hidden />
          </button>
          {!titlebar && !brand && toggleButton}
        </div>
      )}
      {titlebar && brand && <div className={cn(HAIRLINE_BELOW, "h-12")}>{brand}</div>}
      {/* Sized by its links first (basis auto), so the audio stage below takes only the room they leave. Positioned, so
          its hidden live regions scroll and clip with it instead of overflowing the drawer; it never chains a scroll. */}
      <nav
        aria-label={t("nav.label")}
        className={cn(
          "relative mt-2 min-h-0 flex-[1_1_auto] overflow-y-auto overscroll-contain",
          // A short list ends above the thumb instead of at the top of the screen; a long one scrolls as ever.
          phone && "flex flex-col [&>:first-child]:mt-auto [&>*]:shrink-0",
        )}
      >
        {phone && <OutOfBar bar={bar} onSearch={onSearch} onNotifications={onNotifications} />}
        <ul className={NAV_LIST}>
          {listedSections.map((section) => (
            <li key={section.label}>
              {section.to ? (
                <NavLink to={section.to} end className={link}>
                  {section.icon && <section.icon aria-hidden />}
                  {t(section.label)}
                </NavLink>
              ) : (
                <>
                  <button
                    type="button"
                    onClick={() => toggle(section.label)}
                    aria-expanded={!folded.has(section.label)}
                    className="group mt-5 mb-1.5 flex items-center gap-1 rounded-md py-0 pr-3 pl-2.5 text-ui-sm text-muted-foreground hover:text-foreground"
                  >
                    {t(section.label)}
                    <ChevronDown
                      aria-hidden
                      className={cn("size-3 transition-transform", folded.has(section.label) && "-rotate-90")}
                    />
                  </button>
                  <ul className={cn(NAV_LIST, folded.has(section.label) && "hidden")}>
                    {section.items.map((item) => (
                      <li key={item.to}>
                        <NavLink to={item.to} end className={link}>
                          <item.icon aria-hidden />
                          {t(item.label)}
                        </NavLink>
                      </li>
                    ))}
                    {section.label === CONTRACTS_SECTION &&
                      contracts.data?.heinzelmaennchen.map((contract) => {
                        const qualified = `${contract.namespace}:${contract.name}`;
                        return (
                          <li key={qualified}>
                            <NavLink to={contractPath(qualified)} className={link} title={contract.file}>
                              <span aria-hidden className="size-(--icon) shrink-0" />
                              <span className="truncate">{contract.title ?? contract.name}</span>
                            </NavLink>
                          </li>
                        );
                      })}
                  </ul>
                </>
              )}
            </li>
          ))}
        </ul>
        <ProviderNavigation />
        <BookmarkNavigation linkClass={link({ isActive: false })} />
      </nav>
      {/* Spaced from the navigation only while it holds something: an empty slot leaves no band behind. */}
      <div className="not-empty:mt-4 flex shrink-0 flex-col">
        <ViewSlot slot="sidebar" />
        <StatusItems slot="sidebar" className="pb-1" />
      </div>
      {/* The docked sound player sits here, in the flow between the clock line and the account row: the full width of
          the column, never over its neighbours. Empty (and invisible) when the player isn't docked. */}
      {!drawer && <VizStageSlot />}
      <div ref={drawer ? registerDrawerSlot : registerSlot} data-sound-dock className="-mx-2 shrink-0" />
      <Footer closeNavigation={drawer ? onToggle : undefined} leading={phone ? toggleButton : undefined} room={room} />
    </div>
  );
}

/**
 * The gap above the player where the audio Halo and Heinzel swarm stand; empty, and zero height, while they are off.
 * Holding them it fills the room the navigation leaves, between 5 and 20 rem: a long navigation keeps its links and
 * the stage stays a strip; a short one gives the Heinzels the whole gap.
 */
export function VizStageSlot({ narrow = false }: { narrow?: boolean }) {
  const playful = usePlayful();
  const [element, setElement] = useState<HTMLElement | null>(null);
  useEffect(() => {
    setVizStage(element ? { element, playful } : null);
    return () => setVizStage(null);
  }, [element, playful]);
  return (
    <div
      ref={setElement}
      data-viz-stage
      className={cn(
        "relative [container-type:size]",
        narrow ? "shrink-0 not-empty:h-20" : "-mx-2 not-empty:max-h-80 not-empty:min-h-20 not-empty:flex-[999_1_0%]",
      )}
    />
  );
}

const FOLDED = "hz.nav.folded";

/** The navigation sections folded away, remembered in this browser; storage may be unavailable, which is fine. */
function useFolded(): [Set<string>, (label: string) => void] {
  const [folded, setFolded] = useState<Set<string>>(() => {
    try {
      return new Set(JSON.parse(localStorage.getItem(FOLDED) ?? "[]") as string[]);
    } catch {
      return new Set();
    }
  });
  const toggle = (label: string) =>
    setFolded((current) => {
      const next = new Set(current);
      if (!next.delete(label)) next.add(label);
      try {
        localStorage.setItem(FOLDED, JSON.stringify([...next]));
      } catch {
        // Not remembered, still folded for now.
      }
      return next;
    });
  return [folded, toggle];
}

function Rail({ titlebar, onToggle, onSearch, onNotifications }: Omit<Props, "collapsed">) {
  const expert = useExpert();
  return (
    <div className="flex h-full flex-col items-center">
      {titlebar ? (
        // The title bar row over the rail: the expand button sits after the traffic lights and overhangs the main
        // column, whose header starts after it (--titlebar-main-start). The rail's mark row is not needed then.
        <div
          data-titlebar
          // It reaches over the rail's right border and the main column's start up to the top bar, so the row stays one
          // surface and drags there, while no later drag box covers the expand button (index.css).
          className="relative z-10 h-(--titlebar-height) w-[calc(100%+1px+var(--titlebar-main-start))] self-start shrink-0 border-b-[0.5px] border-foreground/20 bg-sidebar"
        >
          <button
            type="button"
            onClick={onToggle}
            aria-expanded={false}
            aria-label={t("nav.expand")}
            title={t("nav.expand")}
            className="absolute top-1 left-[max(0.625rem,var(--titlebar-inset-left))] z-10 flex size-9 items-center justify-center rounded-lg text-icon transition-colors hover:bg-accent/70 [&_svg]:size-(--icon)"
          >
            <PanelLeftOpen aria-hidden />
          </button>
        </div>
      ) : (
        <div className="flex h-12 w-full shrink-0 items-center justify-center border-b-[0.5px] border-foreground/20">
          <button
            type="button"
            onClick={onToggle}
            aria-expanded={false}
            aria-label={t("nav.expand")}
            title={t("nav.expand")}
            className="group flex size-9 items-center justify-center rounded-lg text-icon transition-colors hover:bg-accent/70 [&_svg]:size-(--icon)"
          >
            {/* The theme's mark until the pointer or focus is on it; then what a click does. */}
            <ThemeLogo mark className="size-7 group-hover:hidden group-focus-visible:hidden" />
            <PanelLeftOpen aria-hidden className="hidden group-hover:block group-focus-visible:block" />
          </button>
        </div>
      )}
      <div className="flex w-full shrink-0 flex-col items-center gap-1 border-b-[0.5px] border-foreground/20 py-2">
        <NavLink to="/" end className={railLink} aria-label={t("nav.home")} title={t("nav.home")}>
          <Home aria-hidden />
        </NavLink>
        <BellButton onOpen={onNotifications} className={railLink({ isActive: false })} />
        <button
          type="button"
          onClick={onSearch}
          aria-keyshortcuts="Meta+K Control+K"
          aria-label={t("search.open")}
          title={`${t("search.open")} (⌘K)`}
          className={railLink({ isActive: false })}
        >
          <Search aria-hidden />
        </button>
      </div>
      <nav
        aria-label={t("nav.label")}
        className={cn(RAIL_LIST, "relative min-h-0 flex-1 overflow-y-auto overscroll-contain py-2")}
      >
        {railItems(visibleSections(sections, expert.data)).map((item) => (
          <NavLink key={item.to} to={item.to} end className={railLink} aria-label={t(item.label)} title={t(item.label)}>
            <item.icon aria-hidden />
          </NavLink>
        ))}
        <ProviderNavigation compact />
        <BookmarkNavigation compact linkClass={railLink({ isActive: false })} />
      </nav>
      <div ref={registerSlot} data-sound-dock data-sound-compact="true" className="shrink-0" />
      <Footer compact />
    </div>
  );
}

/** The selected theme's logo (ADR 0044): its wordmark for the mode shown, or its square mark; nothing without one. */
/** The selected theme's branding, as `Branding` draws it. */
function ThemeLogo({ mark = false, className }: { mark?: boolean; className?: string }) {
  return <Branding theme={useSelectedTheme()} dark={useDark()} mark={mark} className={className} />;
}

/** Short role labels, as in a chat app's account line; unknown roles show as they are. */
const ROLE_SHORT: Record<string, string> = {
  engineer: "IC",
  "engineering-manager": "EM",
  "product-manager": "PM",
  "program-manager": "TPM",
};

/** The account at the bottom: the line with name and role, or in the rail just the avatar; both open the same menu. */
function Footer({
  compact = false,
  closeNavigation,
  leading,
  room = "all",
}: {
  compact?: boolean;
  closeNavigation?: () => void;
  /** Before the account: a phone's Close, where the menu button that opened the drawer is. */
  leading?: ReactNode;
  /** What fits beside the buttons: everything, the name without the role, or only a line of its own. */
  room?: "all" | "name" | "lines";
}) {
  const overlayTarget = useOverlayTarget();
  const profile = useProfile();
  const me = profile.data;
  const name = me?.name?.trim() || me?.handle || t("nav.profile");
  const shown = name.split(" ")[0];
  const initial = (me?.name?.trim() || me?.handle?.trim() || "?").slice(0, 1).toUpperCase();
  const role = me?.role ? (ROLE_SHORT[me.role] ?? me.role.replaceAll("-", " ")) : undefined;
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState<{ left: number; top: number; maxHeight: number } | null>(null);
  useLayoutEffect(() => {
    if (!open) {
      setAt(null);
      return;
    }
    const anchor = trigger.current,
      pane = menu.current;
    if (!anchor || !pane) return;
    const place = () => {
      const box = pane.getBoundingClientRect();
      const target = anchor.getBoundingClientRect();
      // Above the account row it gets only the room above the row, and scrolls within it: never over its own trigger.
      const maxHeight = compact ? Math.max(1, viewportBounds().height - 16) : popoverHeight(target);
      setAt({
        ...placePopover(
          target,
          { width: box.width, height: Math.min(box.height, maxHeight) },
          compact ? "right" : "above",
        ),
        maxHeight,
      });
    };
    place();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(place);
    observer?.observe(pane);
    observer?.observe(anchor);
    if (ref.current?.parentElement) observer?.observe(ref.current.parentElement);
    const unwatchViewport = watchViewport(place);
    window.addEventListener("scroll", place, true);
    return () => {
      observer?.disconnect();
      unwatchViewport();
      window.removeEventListener("scroll", place, true);
    };
  }, [open, compact]);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (!ref.current?.contains(event.target as Node) && !menu.current?.contains(event.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [open]);
  const close = () => setOpen(false);
  usePaneFocus({ open, shown: at !== null, pane: menu, opener: trigger, onClose: close, into: "first" });
  return (
    <div
      ref={ref}
      className={cn(
        "relative flex items-center gap-1",
        // The compact controls determine their own height; the divider stays above the whole cluster.
        "shrink-0 border-t-[0.5px] border-foreground/20 [&>button]:shrink-0",
        compact ? "w-full flex-col gap-1 py-2" : cn("-mx-2 px-2", room === "lines" ? "flex-wrap py-0.5" : "h-12"),
      )}
    >
      {open &&
        createPortal(
          <div
            ref={menu}
            role="menu"
            style={at ?? { left: 0, top: 0, visibility: "hidden" }}
            className="viewport-popover fixed z-(--layer-popover) w-64 max-w-[calc(var(--hz-viewport-width,100vw)-1rem)] overflow-y-auto overscroll-contain rounded-xl border border-border bg-popover p-1.5 shadow-xl"
          >
            {me?.email && <p className="truncate px-2.5 pt-1 pb-1.5 text-ui-sm text-muted-foreground">{me.email}</p>}
            <MenuLink to="?settings=" icon={Settings} onSelect={close} shortcut="⌘,">
              {t("nav.settings")}
            </MenuLink>
            <WorkspacesItem
              onSelect={() => {
                close();
                trigger.current?.focus({ preventScroll: true });
              }}
            />
            <MenuLink to="/profile" icon={UserRound} onSelect={close}>
              {t("nav.profile")}
            </MenuLink>
            <MenuLink to="?onboarding=" icon={Sparkles} onSelect={close}>
              {t("account.setup")}
            </MenuLink>
            <MenuLink to="/doctor" icon={Stethoscope} onSelect={close}>
              {t("account.doctor")}
            </MenuLink>
            <ExpertItem />
            <MenuLink to="?panel=help" icon={CircleHelp} onSelect={close}>
              {t("account.help")}
            </MenuLink>
            <SuggestItem onSelect={close} />
            <div className="px-1 py-0.5">
              <InstallApp compact />
            </div>
            <hr className="mx-2 my-1 border-border" />
            <MenuLink to="?panel=changelog" icon={FileClock} onSelect={close}>
              {t("account.changelog")}
            </MenuLink>
            <MenuLink href="https://heinzel.team/guides/first-steps/" icon={Info} onSelect={close}>
              {t("account.learn")}
            </MenuLink>
          </div>,
          overlayTarget(),
        )}
      {leading}
      {compact && <SoundButton compact />}
      {compact && <ThemeButton compact />}
      <button
        ref={trigger}
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={compact ? name : undefined}
        title={[name, me?.role?.replaceAll("-", " ")].filter(Boolean).join(" · ")}
        className={cn(
          "flex min-w-0 items-center gap-2 rounded-lg text-left transition-colors hover:bg-accent/70",
          compact
            ? "size-8 justify-center rounded-full"
            : cn("px-1.5 py-1.5", room === "lines" ? "flex-[1_1_50%]" : "flex-1"),
        )}
      >
        <span
          aria-hidden
          className="flex size-6 shrink-0 items-center justify-center rounded-full bg-accent text-[11px] font-medium text-accent-foreground"
        >
          {initial}
        </span>
        {!compact && (
          <>
            <span className="truncate text-ui">{shown ?? t("nav.profile")}</span>
            {role && room === "all" && <span className="shrink-0 text-ui-sm text-muted-foreground">· {role}</span>}
            <ChevronDown aria-hidden className="size-3.5 shrink-0 text-icon" />
          </>
        )}
      </button>
      {!compact && <SoundButton closeNavigation={closeNavigation} />}
      {!compact && <ThemeButton />}
    </div>
  );
}

type MenuLinkProps = {
  icon: LucideIcon;
  onSelect: () => void;
  shortcut?: string;
  children: React.ReactNode;
} & ({ to: string; href?: never } | { href: string; to?: never });

const accountMenuRow =
  "flex w-full items-center gap-3 rounded-lg px-2.5 py-1.5 text-left text-ui text-foreground/90 transition-colors hover:bg-accent [&_svg]:size-(--icon) [&_svg]:shrink-0 [&_svg]:stroke-[1.75] [&_svg]:text-icon";

/** Mounts with the profile popup, so each opening reads the current native selection. */
function WorkspacesItem({ onSelect }: { onSelect: () => void }) {
  const workspaces = nativeWorkspaces();
  const [name, setName] = useState("");
  const [opening, setOpening] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!workspaces) return;
    let active = true;
    async function readName() {
      try {
        const current = await workspaces?.currentName();
        if (active && typeof current === "string") setName(current.trim());
      } catch {
        // The native sheet is still usable when the current name cannot be read.
      }
    }
    void readName();
    return () => {
      active = false;
    };
  }, [workspaces]);
  if (!workspaces) return null;
  return (
    <button
      ref={button}
      type="button"
      role="menuitem"
      aria-haspopup="dialog"
      aria-label={[t("account.workspaces"), name].filter(Boolean).join(" ")}
      disabled={opening}
      className={accountMenuRow}
      onClick={async () => {
        setOpening(true);
        try {
          if ((await workspaces.open()) && button.current) onSelect();
        } catch {
          // A temporarily unavailable native sheet leaves the menu open for another attempt.
        } finally {
          if (button.current) setOpening(false);
        }
      }}
    >
      <Network aria-hidden />
      <span className="shrink-0">{t("account.workspaces")}</span>
      {name && (
        <span className="ml-auto min-w-0 truncate text-right text-ui-sm text-muted-foreground" title={name}>
          {name}
        </span>
      )}
    </button>
  );
}

/** One row of the account menu: a screen of the app, or an external page in a new tab. */
function MenuLink({ icon: Icon, onSelect, shortcut, children, ...target }: MenuLinkProps) {
  const tail = shortcut ? (
    <kbd className="ml-auto font-sans text-xs text-muted-foreground">{shortcut}</kbd>
  ) : target.href ? (
    <ExternalLink aria-hidden className="ml-auto !size-3.5" />
  ) : null;
  return target.to === undefined ? (
    <a
      role="menuitem"
      href={target.href}
      target="_blank"
      rel="noreferrer"
      className={accountMenuRow}
      onClick={onSelect}
    >
      <Icon aria-hidden />
      {children}
      {tail}
    </a>
  ) : (
    <NavLink role="menuitem" to={target.to} className={accountMenuRow} onClick={onSelect}>
      <Icon aria-hidden />
      {children}
      {tail}
    </NavLink>
  );
}

/** "Suggest a change" and what became of it (ADR 0141): only when a tracker takes it. */
function SuggestItem({ onSelect }: { onSelect: () => void }) {
  if (!usePointReady()) return null;
  return (
    <>
      <Button
        variant="ghost"
        role="menuitem"
        aria-keyshortcuts={POINT_KEYSHORTCUTS}
        {...POINT_WARM}
        onClick={() => {
          onSelect();
          requestMenuAction("suggest");
        }}
        className="h-auto w-full justify-start gap-3 px-2.5 py-1.5 text-left text-ui font-normal text-foreground/90 [&_svg]:size-(--icon) [&_svg]:stroke-[1.75] [&_svg]:text-icon"
      >
        <MousePointerClick aria-hidden />
        {t("point.start")}
        <kbd className="ml-auto font-sans text-xs text-muted-foreground">{POINT_KEY}</kbd>
      </Button>
      <MenuLink to={SUGGESTIONS} icon={ListChecks} onSelect={onSelect}>
        {t("point.list")}
      </MenuLink>
    </>
  );
}

/** Expert mode from the account menu: lists every screen and command when on (ADR 0041); takes effect at once. */
function ExpertItem() {
  const expert = useExpert();
  const change = useSetExpert();
  const on = expert.data?.expert ?? false;
  return (
    <button
      type="button"
      role="menuitemcheckbox"
      aria-checked={on}
      disabled={!expert.data || change.isPending}
      onClick={() => change.mutate(!on)}
      className="flex w-full items-center gap-3 rounded-lg px-2.5 py-1.5 text-left text-ui text-foreground/90 transition-colors hover:bg-accent disabled:opacity-50 [&_svg]:size-(--icon) [&_svg]:shrink-0 [&_svg]:stroke-[1.75] [&_svg]:text-icon"
    >
      <GraduationCap aria-hidden />
      {t("settings.expert")}
      <span
        aria-hidden
        className={cn("relative ml-auto h-4 w-7 rounded-full transition-colors", on ? "bg-switch" : "bg-accent")}
      >
        <span
          className={cn(
            "absolute top-0.5 left-0.5 size-3 rounded-full bg-white transition-transform",
            on && "translate-x-3",
          )}
        />
      </span>
    </button>
  );
}

function ThemeButton({ compact = false }: { compact?: boolean }) {
  const [theme, toggleTheme] = useTheme();
  return (
    <Button
      variant="ghost"
      size="icon"
      onClick={toggleTheme}
      aria-label={t("theme.toggle")}
      title={t("theme.toggle")}
      className={cn("text-icon", compact && "size-7")}
    >
      {theme === "dark" ? <Sun aria-hidden /> : <Moon aria-hidden />}
    </Button>
  );
}
