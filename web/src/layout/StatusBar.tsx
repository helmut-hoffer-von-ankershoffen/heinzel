// The status bar under the screen: hz's version on the left; the meeting running now or the next
// one, and a clock, on the right, then what modules add (ADR 0056). The meeting comes from `hz org agenda` (the bound calendar), refreshed each minute.

import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Info as InfoIcon, MousePointerClick, TriangleAlert } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { requestMenuAction } from "@/about/menu";
import { useChangelog, useInfo, useReleased } from "@/api/queries";
import { eventLink, useMeetings } from "@/calendar/meetings";
import { NATIVE_FOOTER, StatusItems, useShown } from "@/components/Contributions";
import { FooterItem } from "@/components/FooterItem";
import { FooterLayout, FooterMore, FooterPart, FooterWord, useOpenFooterOverflow } from "@/components/FooterLayout";
import { HeinzelSwarm } from "@/components/HeinzelSwarm";
import { PaneAction } from "@/components/PaneActions";
import { Prose } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { POINT_KEY, POINT_KEYSHORTCUTS, POINT_WARM, usePointReady } from "@/features/point/entry";
import { AutoUpdate } from "@/features/runtime/updates/AutoUpdate";
import { shownVersion, t } from "@/i18n";
import { releaseTime } from "@/lib/releaseTime";
import { cn } from "@/lib/utils";
import { installedTime, zoneDateTime } from "@/lib/zoneTime";
import { UpdateStatus } from "../features/runtime/UpdateStatus";
import { clock } from "./agendaModel";
import { CalendarGlyph } from "./CalendarGlyph";
import { CalendarFooterBody, useCalendarPane } from "./CalendarPane";
import { calendarActions } from "./CalendarSummary";
import { openText } from "./calendarModel";
import { DurableHeinzelStatus } from "./DurableHeinzelStatus";
import { HealthStatus } from "./HealthStatus";
import { PluginsPending } from "./PluginsPending";

function useNow(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const tick = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(tick);
  }, []);
  return now;
}

const RELEASES = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/tag";

/** Keep the version pane focused on the installed release rather than repeating the full history. */
function installedReleaseNotes(changelog: string, version: string): string | null {
  const escaped = version.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const heading = new RegExp(`^##\\s+\\[?${escaped}\\]?(?:\\s|\\(|$).*?$`, "m");
  const match = heading.exec(changelog);
  if (!match) return null;
  const start = match.index + match[0].length;
  const next = /^##\s+/gm;
  next.lastIndex = start;
  const end = next.exec(changelog)?.index ?? changelog.length;
  return changelog.slice(start, end).trim() || null;
}

type DesktopAbout = { version: string; path?: string };
/** The native shell's own build and when this device first ran it (its install or update), or null when unknown. */
type NativeBuild = { version: string; build: string; observedSince?: string | null };
type DesktopBridge = { about?: () => Promise<DesktopAbout>; appBuild?: NativeBuild };

const nativeBuild = (): NativeBuild | null => {
  const build = (window as Window & { heinzelDesktop?: DesktopBridge }).heinzelDesktop?.appBuild;
  return build && typeof build.version === "string" && typeof build.build === "string" ? build : null;
};

const knownTime = (value: string | null | undefined, format: (value: string) => string) => {
  if (!value || Number.isNaN(Date.parse(value))) return t("status.unknown");
  return format(value);
};

/**
 * The desktop app's own version, only inside the desktop app (the bridge `about`); null in a plain browser. The About
 * dialog shares this query key, so the cache holds the bridge's whole answer and this hook selects the version.
 */
function useDesktopVersion() {
  const about = (window as Window & { heinzelDesktop?: DesktopBridge }).heinzelDesktop?.about;
  return useQuery({
    queryKey: ["desktop", "about"],
    queryFn: async (): Promise<DesktopAbout | null> => (await about?.()) ?? null,
    select: (answer) => answer?.version ?? null,
    enabled: Boolean(about),
    staleTime: Infinity,
    retry: false,
  });
}

/** The installed version, its mascot, concise tagline and release link. */
function ReleaseNotes({ version }: { version: string }) {
  const changelog = useChangelog(false);
  const desktop = useDesktopVersion().data;
  const installed = useInfo().data?.installed;
  const native = nativeBuild();
  const response = useReleased(version).data;
  const time = response?.version === version ? response : undefined;
  const publication = time?.source === "github";
  const when = time?.source ? releaseTime(publication ? time.published_at : null, time.day) : null;
  const notes = typeof changelog.data === "string" ? installedReleaseNotes(changelog.data, version) : null;
  return (
    <div className="px-1.5 pb-1" aria-busy={changelog.isPending}>
      <section
        aria-label={t("status.about")}
        className="mb-2 flex items-center justify-between gap-2 border-b border-border pb-2"
      >
        <span role="img" aria-label={t("app.name")} className="shrink-0">
          <HeinzelSwarm className="size-10" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-[10px] leading-tight font-medium">
            <span className="block">{t("status.tagline")}</span>
            <span className="block">{t("status.origin")}</span>
          </p>
          <div className="mt-1 text-[10px] leading-tight font-medium text-muted-foreground">
            <span className="block">{t("status.workspaceVersion", { version })}</span>
            <span className="block">
              {t("status.workspaceInstalled", { when: knownTime(installed, installedTime) })}
            </span>
            {desktop && <span className="block">{t("status.desktop", { version: desktop })}</span>}
            {native && (
              <>
                <span className="block">{t("status.nativeApp", { version: native.version, build: native.build })}</span>
                <span className="block">
                  {t("status.nativeObserved", {
                    when: knownTime(native.observedSince, (value) => zoneDateTime(new Date(value))),
                  })}
                </span>
              </>
            )}
            {when && (
              <span className="block">{t(publication ? "status.released" : "status.changelogDate", { when })}</span>
            )}
          </div>
        </div>
        <PaneAction ghost icon={InfoIcon} onClick={() => requestMenuAction("about")}>
          {t("about.open")}
        </PaneAction>
        <PaneAction ghost icon={ExternalLink} href={`${RELEASES}/v${version}`}>
          {t("status.release")}
        </PaneAction>
      </section>
      {notes && (
        <div className="max-h-64 overflow-y-auto pr-1 text-xs">
          <Prose>{notes}</Prose>
        </div>
      )}
    </div>
  );
}

/** The current and upcoming meetings share one compact entry: the Ledger glyph and a read-only pane. */
function MeetingItem({ now, onOpen, panelOpen }: Readonly<{ now: Date; onOpen: () => void; panelOpen: boolean }>) {
  const ms = now.getTime();
  const pane = useCalendarPane(ms);
  const cards = useMeetings();
  const meeting = useShown("org:meeting", "footer");
  if (!meeting) return null;
  const { model, active, upcoming, agenda, since } = pane;
  const url = eventLink(cards.data?.first ?? null, cards.data);
  const webLink = url && cards.data?.web_label ? { label: cards.data.web_label, url } : null;
  const unavailable = model.kind === "unknown";
  const open = openText(agenda.data, ms);
  const waiting = agenda.data?.unanswered ?? 0;
  const old = since === null ? null : t("calendar.offline.asOf", { time: clock(since, pane.zone ?? null) });
  const spoken = [old, model.description, open, waiting > 0 ? t("calendar.answer.waiting", { count: waiting }) : null];
  return (
    // Opening the calendar closes this pane, so it never stays over the panel it opened.
    <FooterItem
      label="Calendar"
      triggerLabel={`Calendar: ${spoken.filter(Boolean).join("; ")}`}
      state={unavailable ? "bad" : old ? "warn" : "off"}
      content={
        <span className="relative inline-flex">
          {/* Not fresh: it pales, and says since when; what it counted down to may have moved. */}
          <span className={old ? "opacity-50" : undefined}>
            <CalendarGlyph model={model} />
          </span>
          {old && (
            <TriangleAlert aria-hidden className="absolute -bottom-1 -left-1.5 size-3.5 fill-background text-warn" />
          )}
          {waiting > 0 && (
            <span
              data-unanswered=""
              aria-hidden="true"
              className="absolute -top-1.5 -right-2 inline-flex h-3.5 min-w-3.5 items-center justify-center rounded-full border border-dashed border-current bg-background px-0.5 text-[10px] leading-none font-semibold"
            >
              {waiting > 9 ? "9+" : waiting}
            </span>
          )}
        </span>
      }
      word="Calendar"
      quiet={panelOpen}
      paneName="Calendar summary"
      hideHeading
      actions={calendarActions({
        active,
        upcoming,
        onOpen,
        writable: agenda.data?.writable,
        full: pane.full && pane.act,
        link: webLink,
      })}
      popoverClassName="w-[min(24rem,calc(var(--hz-viewport-width,100vw)_-_2rem))]"
    >
      <CalendarFooterBody pane={pane} now={ms} />
    </FooterItem>
  );
}

function SuggestItem() {
  const openMore = useOpenFooterOverflow();
  return (
    <Button
      variant="ghost"
      size="icon"
      className="h-8 w-auto min-w-8 gap-0 px-1 text-muted-foreground hover:text-foreground"
      aria-label={t("point.start")}
      title={`${t("point.start")} (${POINT_KEY})`}
      aria-keyshortcuts={POINT_KEYSHORTCUTS}
      {...POINT_WARM}
      onClick={() => {
        openMore?.(false); // it would lie over the page that is pointed at
        requestMenuAction("suggest");
      }}
    >
      <MousePointerClick aria-hidden />
      <FooterWord first>{t("point.start")}</FooterWord>
    </Button>
  );
}

export function StatusBar({
  onOpenCalendar = () => {},
  calendarOpen = false,
  navigation,
}: Readonly<{
  onOpenCalendar?: () => void;
  /** On a phone the bar leads with the navigation; what then has no room, the version first, is under More. */
  navigation?: ReactNode;
  /** The calendar panel is on screen: the footer pane would only float over it and repeat it. */
  calendarOpen?: boolean;
}>) {
  const info = useInfo();
  const now = useNow();
  const suggest = usePointReady();
  return (
    <>
      <AutoUpdate />
      {/* The navigation is beside the footer, not in it: it is always all there, while the footer's items make room for
          each other in what is left. One row, so crossing a phone's width never mounts the items anew. */}
      <div className="workspace-footer flex h-12 shrink-0 items-center border-t-[0.5px] border-foreground/20">
        {navigation}
        <FooterLayout
          thumb={navigation !== undefined}
          className={cn(
            "h-full flex-1 overflow-visible text-ui text-muted-foreground",
            navigation ? "gap-0.5 pr-1" : "gap-2 px-4",
          )}
        >
          {/* On a phone the items stand at the right edge, whichever of them are there. */}
          {navigation && <span aria-hidden="true" className="ml-auto" />}
          <FooterPart id="@version" priority={navigation ? 5 : 950}>
            {info.data && (
              <FooterItem
                label={`v${shownVersion(info.data.version)}`}
                state="off"
                text={`v${shownVersion(info.data.version)}`}
                align="left"
                freeform="The about card links to its release on GitHub and the release notes are prose with their own links."
                popoverClassName="w-[min(28rem,calc(var(--hz-viewport-width,100vw)_-_2rem))]"
              >
                <ReleaseNotes version={info.data.version} />
              </FooterItem>
            )}
          </FooterPart>
          {/* On the desktop this gap, not the version, keeps the other items at the right edge: also while the answer
              that names the version is out, and when the version is under More. An open pane stays with its icon. The
              negative margin takes back the second space between items. */}
          {!navigation && <span aria-hidden="true" className="-mr-2 ml-auto" />}
          <FooterPart id="@plugins-pending" priority={110} label={t("pluginsPending.title")}>
            <PluginsPending />
          </FooterPart>
          <FooterPart id="@updates" priority={100} label={t("updates.title")}>
            <UpdateStatus />
          </FooterPart>
          <FooterPart id="@heinzels" priority={70} label={t("nav.heinzelmaennchen")}>
            <DurableHeinzelStatus />
          </FooterPart>
          <FooterPart id="@health" priority={90} label={t("health.title")}>
            <HealthStatus />
          </FooterPart>
          {/* Even the generic error promotion keeps this contribution below the version priority. */}
          {/* On a phone the countdown has a fixed place, whatever a plugin asks for its item. The navigation leaves room
              for it (phoneBar.ts); a footer that measured itself before the navigation gave way must not hide it. */}
          <FooterPart id="@meeting" priority={725} pinned={navigation !== undefined}>
            <MeetingItem now={now} onOpen={onOpenCalendar} panelOpen={calendarOpen} />
          </FooterPart>
          {suggest && (
            // The least of the items: where the bar is narrow it is the first to stand under More.
            <FooterPart id="@suggest" priority={1} label={t("point.start")}>
              <SuggestItem />
            </FooterPart>
          )}
          <FooterMore />
          <StatusItems slot="footer" except={NATIVE_FOOTER} measured />
        </FooterLayout>
      </div>
    </>
  );
}
