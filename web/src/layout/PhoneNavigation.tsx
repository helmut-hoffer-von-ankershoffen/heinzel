// A phone's navigation, under the thumb: the left part of the bottom bar. The menu button opens every entry with its
// name (the drawer); Today, Notifications and Search stand beside it, then the entries this person opens most, as many
// as fit, and Play or Pause for a chosen sound, whose player is in the drawer. So the page keeps the whole width, and
// what the rail offered with one tap for most uses still takes one. With larger text less fits (phoneBar.ts); what the
// bar gives up is in the drawer.

import { FileText, Home, Menu, Pause, Play, Search } from "lucide-react";
import { useEffect, useMemo } from "react";
import { createPortal } from "react-dom";
import { matchPath, NavLink, useLocation } from "react-router";
import { useExpert } from "@/api/queries";
import { useEffectRunner } from "@/components/Contributions";
import { CountBadge, namedCount } from "@/components/CountBadge";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { usePlayToggle } from "@/sound/SoundControls";
import { BellButton, useUnread } from "./NotificationCenter";
import { railItems, sections, visibleSections } from "./navigation";
import { mostUsed, noteUse } from "./navUse";
import { ProviderLink, useProviderEntries } from "./ProviderNavigation";
import { noteButton, usePhoneBar } from "./phoneBar";

const target = ({ isActive }: { isActive: boolean }) =>
  cn(
    "relative flex size-11 shrink-0 items-center justify-center rounded-lg text-icon transition-colors active:bg-accent/70 [&_svg]:size-(--icon) [&_svg]:stroke-[1.75]",
    isActive && "bg-accent text-accent-foreground",
  );

/** The number's left edge is fixed on the icon's corner, so "99+" grows into the button's own free side. */
const BADGE = "top-1 left-[calc(50%+1px)]";

// The trigger moves to the chat header and back. Follow its current element across those moves.
function measureButton(element: HTMLButtonElement | null) {
  if (!element) return;
  const measure = () => noteButton(element.getBoundingClientRect().width);
  measure();
  if (typeof ResizeObserver === "undefined") return;
  const observer = new ResizeObserver(measure);
  observer.observe(element);
  return () => observer.disconnect();
}

export function PhoneNavigation({
  menuHost,
  onPage,
  width,
  onOpenNavigation,
  onSearch,
  onNotifications,
}: {
  menuHost?: HTMLElement | null;
  onPage?: () => void;
  width: number;
  onOpenNavigation: () => void;
  onSearch: () => void;
  onNotifications: () => void;
}) {
  const expert = useExpert();
  const location = useLocation();
  const providers = useProviderEntries();
  const { run, dialog } = useEffectRunner();
  const screens = railItems(visibleSections(sections, expert.data));
  // Installed plugins first: with nothing opened yet, what a person installed says more than hz's own lists.
  const known = [...providers.map((entry) => entry.id), ...screens.map((item) => item.to)];
  const key = known.join("\n");
  // Chosen once for as long as the app is open: a button never moves away from under the thumb.
  const sound = usePlayToggle();
  const bar = usePhoneBar(width);
  const room = bar.entries;
  const picked = useMemo(() => new Set(mostUsed(key ? key.split("\n") : [], room)), [key, room]);
  const open =
    providers.find((entry) => entry.active)?.id ??
    screens.find((item) => matchPath({ path: item.to, end: true }, location.pathname))?.to;
  useEffect(() => {
    if (open) noteUse(open);
  }, [open]);
  const unread = useUnread();
  // What waits behind the menu button: entries, and the notices once their bell is in there too.
  const elsewhere = providers
    .filter((entry) => !picked.has(entry.id))
    .reduce((sum, entry) => sum + entry.count, bar.notifications ? 0 : unread);
  const menu = namedCount(t("nav.openMenu"), elsewhere, t("nav.waitingWord"));
  const trigger = (
    <Button
      ref={measureButton}
      type="button"
      variant="ghost"
      size="icon"
      onClick={(event) => {
        event.currentTarget.focus({ preventScroll: true });
        onOpenNavigation();
      }}
      aria-haspopup="dialog"
      aria-label={menu}
      title={menu}
      className={target({ isActive: false })}
    >
      <Menu aria-hidden />
      <CountBadge count={elsewhere} className={cn("absolute", BADGE)} />
    </Button>
  );
  return (
    <nav aria-label={t("nav.quick")} data-phone-navigation="" className="flex shrink-0 items-center pl-1">
      {menuHost && onPage ? (
        <>
          <PageButton onPage={onPage} />
          {createPortal(trigger, menuHost)}
        </>
      ) : (
        trigger
      )}
      {bar.today && (
        <NavLink to="/" end className={target} aria-label={t("nav.home")} title={t("nav.home")}>
          <Home aria-hidden />
        </NavLink>
      )}
      {bar.notifications && <BellButton onOpen={onNotifications} className={target({ isActive: false })} />}
      {bar.search && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          onClick={onSearch}
          aria-label={t("search.open")}
          title={t("search.open")}
          className={target({ isActive: false })}
        >
          <Search aria-hidden />
        </Button>
      )}
      {providers
        .filter((entry) => picked.has(entry.id))
        .map((entry) => (
          <ProviderLink key={entry.id} entry={entry} icon run={run} className={target} badge={BADGE} />
        ))}
      {screens
        .filter((item) => picked.has(item.to))
        .map((item) => (
          <NavLink key={item.to} to={item.to} end className={target} aria-label={t(item.label)} title={t(item.label)}>
            <item.icon aria-hidden />
          </NavLink>
        ))}
      {sound && bar.sound && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          onClick={sound.act}
          aria-label={sound.label}
          title={sound.label}
          className={target({ isActive: false })}
        >
          {sound.playing ? <Pause aria-hidden /> : <Play aria-hidden />}
        </Button>
      )}
      {dialog}
    </nav>
  );
}

export function PageButton({ onPage }: { onPage: () => void }) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      aria-label={t("head.back")}
      title={t("head.back")}
      className={target({ isActive: false })}
      onClick={onPage}
    >
      <FileText aria-hidden />
    </Button>
  );
}
