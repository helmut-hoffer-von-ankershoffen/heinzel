// A phone's navigation, under the thumb: the left part of the bottom bar. The menu button opens every entry with its
// name (the drawer); Today, Notifications and Search stand beside it, then the entries this person opens most, as many
// as fit, and Play or Pause for a chosen sound, whose player is in the drawer. So the page keeps the whole width, and
// what the rail offered with one tap for most uses still takes one.
import { Home, Menu, Pause, Play, Search } from "lucide-react";
import { useEffect, useMemo } from "react";
import { matchPath, NavLink, useLocation } from "react-router";
import { useExpert } from "@/api/queries";
import { useEffectRunner } from "@/components/Contributions";
import { CountBadge, namedCount } from "@/components/CountBadge";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { usePlayToggle } from "@/sound/SoundControls";
import { BellButton } from "./NotificationCenter";
import { railItems, sections, visibleSections } from "./navigation";
import { mostUsed, noteUse } from "./navUse";
import { ProviderLink, useProviderEntries } from "./ProviderNavigation";

/** Under this width a page needs the whole screen: no rail beside it, the navigation in the bottom bar. */
export const PHONE_WIDTH = 480;
/** A thumb's target; the bar's buttons stand side by side without gaps. */
const TARGET = 44;
/** The menu button, Today, Notifications and Search; and the room the meeting and More need on the right. */
const FIXED = 4;
const STATUS = 2 * TARGET;

/** How many of the most used entries fit beside the fixed buttons on a screen this wide; `sound`: Play stands there too. */
export const roomFor = (width: number, sound = false) =>
  Math.max(0, Math.min(4, Math.floor((width - 8 - FIXED * TARGET - STATUS) / TARGET) - Number(sound)));

const target = ({ isActive }: { isActive: boolean }) =>
  cn(
    "relative flex size-11 shrink-0 items-center justify-center rounded-lg text-icon transition-colors active:bg-accent/70 [&_svg]:size-(--icon) [&_svg]:stroke-[1.75]",
    isActive && "bg-accent text-accent-foreground",
  );

/** The number's left edge is fixed on the icon's corner, so "99+" grows into the button's own free side. */
const BADGE = "top-1 left-[calc(50%+1px)]";

export function PhoneNavigation({
  width,
  onOpenNavigation,
  onSearch,
  onNotifications,
}: {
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
  const room = roomFor(width, sound !== null);
  const picked = useMemo(() => new Set(mostUsed(key ? key.split("\n") : [], room)), [key, room]);
  const open =
    providers.find((entry) => entry.active)?.id ??
    screens.find((item) => matchPath({ path: item.to, end: true }, location.pathname))?.to;
  useEffect(() => {
    if (open) noteUse(open);
  }, [open]);
  const elsewhere = providers.filter((entry) => !picked.has(entry.id)).reduce((sum, entry) => sum + entry.count, 0);
  const menu = namedCount(t("nav.openMenu"), elsewhere, t("nav.waitingWord"));
  return (
    <nav aria-label={t("nav.quick")} data-phone-navigation="" className="flex shrink-0 items-center pl-1">
      <Button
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
      <NavLink to="/" end className={target} aria-label={t("nav.home")} title={t("nav.home")}>
        <Home aria-hidden />
      </NavLink>
      <BellButton onOpen={onNotifications} className={target({ isActive: false })} />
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
      {sound && (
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
