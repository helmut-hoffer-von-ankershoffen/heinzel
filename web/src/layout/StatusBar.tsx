// The status bar under the screen: hz's version on the left; the meeting running now or the next
// one, and a clock, on the right, then what modules add (ADR 0056). The meeting comes from `hz org agenda` (the bound calendar), refreshed each minute.

import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Info as InfoIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { requestMenuAction } from "@/about/menu";
import { useChangelog, useInfo, useReleased } from "@/api/queries";
import { NATIVE_FOOTER, StatusItems, useShown } from "@/components/Contributions";
import { FooterItem } from "@/components/FooterItem";
import { FooterLayout, FooterMore, FooterPart } from "@/components/FooterLayout";
import { HeinzelSwarm } from "@/components/HeinzelSwarm";
import { PaneAction } from "@/components/PaneActions";
import { Prose } from "@/components/Prose";
import { AutoUpdate } from "@/features/runtime/updates/AutoUpdate";
import { t } from "@/i18n";
import { releaseTime } from "@/lib/releaseTime";
import { installedTime, zoneDateTime, zoneTime } from "@/lib/zoneTime";
import { UpdateStatus } from "../features/runtime/UpdateStatus";
import { useAgenda } from "./agenda";
import { CalendarGlyph } from "./CalendarGlyph";
import { CalendarSummary, calendarActions } from "./CalendarSummary";
import { type AgendaData, glyphModel } from "./calendarModel";
import { DurableHeinzelStatus } from "./DurableHeinzelStatus";
import { HealthStatus } from "./HealthStatus";
import { NativeFooterSlot, useNativeFooter } from "./nativeFooter";
import { PluginsPending } from "./PluginsPending";
import { SignInProblem } from "./SignInProblem";

type Meeting = AgendaData["current"] & object;

function useNow(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const tick = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(tick);
  }, []);
  return now;
}

const time = (date: Date, zone?: string | null) => zoneTime(date, zone ?? undefined);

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
            <span className="block">{t("status.backend", { version })}</span>
            <span className="block">{t("status.backendInstalled", { when: knownTime(installed, installedTime) })}</span>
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
function MeetingItem({ now, onOpen }: { now: Date; onOpen: () => void }) {
  const agenda = useAgenda();
  const meeting = useShown("org:meeting", "footer");
  const ms = now.getTime();
  const boundary = [agenda.data?.current?.end, agenda.data?.next?.start]
    .filter((value): value is string => Boolean(value))
    .map(Date.parse)
    .filter((value) => value > agenda.dataUpdatedAt && value <= ms);
  useEffect(() => {
    if (boundary.length) void agenda.refetch();
  }, [agenda.refetch, boundary.length]);
  if (!meeting) return null;
  const model = glyphModel({ agenda: agenda.data, failed: agenda.isError, pending: agenda.isPending, now: ms });
  const zone = agenda.data?.timezone;
  const events = [agenda.data?.current, agenda.data?.next].filter((e): e is Meeting => Boolean(e));
  const active =
    events
      .filter((e) => Date.parse(e.start) <= ms && ms < Date.parse(e.end))
      .sort((a, b) => Date.parse(b.start) - Date.parse(a.start))[0] ?? null;
  const next = agenda.data?.next;
  const upcoming = next && Date.parse(next.start) > ms ? next : null;
  const unavailable = model.kind === "unknown";
  return (
    // Opening the calendar closes this pane, so it never stays over the panel it opened.
    <FooterItem
      label="Calendar"
      triggerLabel={`Calendar: ${model.description}`}
      state={unavailable ? "bad" : "off"}
      content={<CalendarGlyph model={model} />}
      className="px-0"
      paneName="Calendar summary"
      hideHeading
      actions={calendarActions({
        active,
        upcoming,
        onOpen,
        writable: agenda.data?.writable,
        full: !agenda.isPending && !agenda.isError && !agenda.data?.problem,
      })}
      popoverClassName="w-[min(24rem,calc(var(--hz-viewport-width,100vw)_-_2rem))]"
    >
      {agenda.isPending ? (
        <p className="p-3">Loading calendar…</p>
      ) : agenda.isError ? (
        <p className="p-3">Calendar unavailable. Try again later.</p>
      ) : agenda.data?.problem ? (
        <div className="space-y-2 p-3">
          <p className="text-[17px] font-semibold">Calendar</p>
          <SignInProblem problem={agenda.data.problem} />
        </div>
      ) : (
        <CalendarSummary
          model={model}
          active={active}
          upcoming={upcoming}
          now={ms}
          zone={zone}
          clock={(iso) => time(new Date(iso), zone)}
        />
      )}
    </FooterItem>
  );
}

export function StatusBar({ onOpenCalendar = () => {} }: { onOpenCalendar?: () => void }) {
  const info = useInfo();
  const now = useNow();
  const native = useNativeFooter();
  return (
    <>
      <AutoUpdate />
      <FooterLayout
        className="h-12 shrink-0 gap-2 overflow-visible border-t-[0.5px] border-foreground/20 px-4 text-ui text-muted-foreground"
        style={
          native ? { height: 48 + native.bottom, paddingBottom: native.bottom, paddingLeft: native.width } : undefined
        }
      >
        {native && <NativeFooterSlot metrics={native} />}
        {!native && (
          <FooterPart id="@version" priority={950} className="mr-auto">
            {info.data && (
              <FooterItem
                label={`v${info.data.version}`}
                state="off"
                text={`v${info.data.version}`}
                align="left"
                freeform="The about card links to its release on GitHub and the release notes are prose with their own links."
                popoverClassName="w-[min(28rem,calc(var(--hz-viewport-width,100vw)_-_2rem))]"
              >
                <ReleaseNotes version={info.data.version} />
              </FooterItem>
            )}
          </FooterPart>
        )}
        {native && <div className="mr-auto" />}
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
        <FooterPart id="@meeting" priority={725}>
          <MeetingItem now={now} onOpen={onOpenCalendar} />
        </FooterPart>
        <FooterMore />
        <StatusItems slot="footer" except={NATIVE_FOOTER} measured />
      </FooterLayout>
    </>
  );
}
