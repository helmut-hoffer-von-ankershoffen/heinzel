// Settings opens to grouped pages. Search spans the workspace and app settings from any page.

import { FolderOpen, Monitor, Moon, RotateCw, Sun, Trash2, X } from "lucide-react";
import { type ReactNode, useEffect, useEffectEvent, useId, useLayoutEffect, useRef, useState } from "react";
import type { SchemaConfigReport, SchemaSettingInfo } from "@/api/client";
import {
  useConfig,
  useExpert,
  useInfo,
  useNavigation,
  usePlugins,
  usePointAnswer,
  useRevealConfig,
  useSetExpert,
} from "@/api/queries";
import { VisualizationSettings } from "@/audio/VisualizationSettings";
import { ContributionControls, ContributionToggles } from "@/components/Contributions";
import { Loaded } from "@/components/common";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { SearchField } from "@/components/ui/search-field";
import { type Segment, SegmentedControl } from "@/components/ui/segmented";
import { Switch } from "@/components/ui/switch";
import { ScheduledTasks } from "@/heinzel/takeover/ScheduledTasks";
import { type MessageKey, t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";
import { ChatChannelSettings } from "@/notifications/ChatChannelSettings";
import { NotificationSettings } from "@/notifications/NotificationSettings";
import { PushSettings } from "@/notifications/PushSettings";
import { SaveOnClickSettings } from "@/plugins/SaveOnClickSettings";
import { ViewSlot } from "@/plugins/Views";
import { SoundSettings } from "@/sound/SoundControls";
import { WorkspacesSettings } from "@/workspaces/WorkspacesSettings";
import { useWorkspaces } from "@/workspaces/workspaces";
import { AiAccessSetting } from "./AiAccessSetting";
import { AiSettings } from "./AiSettings";
import { BrowserSettings } from "./BrowserSettings";
import { ConnectorsSection } from "./ConnectorsSection";
import { takesSearchKey, WEB_SEARCH } from "./connectorSearch";
import { DaemonSettings } from "./DaemonSettings";
import { FROM_CLAUDE, FromClaudeSection } from "./FromClaudeSection";
import { McpSettings } from "./McpSettings";
import { ModuleHeader, PluginsSection } from "./PluginsSection";
import { ProjectFileNotice } from "./ProjectFileNotice";
import { pendingSettings, usePendingSettings } from "./pendingSettings";
import { Row } from "./SettingControls";
import { type Aim, SettingsFound, useFoundConnectors } from "./SettingsFound";
import { matchesSettings, ScopeHeading, SettingsNavigation, SettingsOverview } from "./SettingsNavigation";
import { PendingSettingNames, SettingsRestartBar } from "./SettingsRestartBar";
import type { JsonSchema } from "./settingSchema";
import {
  CONNECTORS,
  FILES,
  group,
  inWords,
  loadedPlugins,
  NIGHT_SETTINGS,
  PLUGINS,
  plainSummary,
  resolvePage,
  SKILL_SETTINGS,
  STANDS_IN,
  settingPage,
  settingsNav,
  WEB_SEARCH_SETTINGS,
} from "./settingsSections";
import { settingVisibility } from "./settingVisibility";
import { ThemePreviews } from "./ThemePreviews";
import { type Mode, useMode } from "./theme";
import { WebServerSettings } from "./WebServerSettings";

type Props = {
  section: string | null;
  initialQuery: string;
  onSection: (section: string) => void;
  onClose: () => void;
};

export function SettingsDialog({ section, initialQuery, onSection, onClose }: Props) {
  const config = useConfig();
  const name = useWorkspaces({ follow: false }).data?.name?.trim();
  const workspace = name || t("settings.scope.workspace");
  const [query, setQuery] = useState(initialQuery);
  const titleId = useId();
  const promptId = useId();
  const pending = usePendingSettings();
  // Closing with changes that wait for a restart asks first: restart now, apply at next restart, or discard.
  const [asking, setAsking] = useState(false);
  const [start, setStart] = useState(0);
  const [serverWorking, setServerWorking] = useState(false);
  const [closeWhenApplied, setCloseWhenApplied] = useState(false);
  const unsaved = pending.changes.length > 0 && !pending.saved;
  const requestClose = () => {
    if (serverWorking) return;
    if (unsaved) setAsking(true);
    else onClose();
  };
  const box = useRef<HTMLDivElement>(null);
  const question = useRef<HTMLDivElement>(null);
  const continueEditing = () => setAsking(false);
  usePaneFocus({ open: true, pane: box, onClose: requestClose });
  usePaneFocus({ open: asking, pane: question, into: "none", onClose: continueEditing });
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: a click on the backdrop closes it; Escape and the close button do for keyboards
    <div
      className="viewport-overlay viewport-sheet fixed z-(--layer-modal) flex items-center justify-center bg-black/50"
      onMouseDown={asking ? continueEditing : requestClose}
    >
      <div
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onMouseDown={(event) => event.stopPropagation()}
        className="flex h-[min(52rem,100%)] w-[min(64rem,100%)] flex-col overflow-hidden rounded-xl border border-border bg-popover shadow-2xl max-sm:rounded-none max-sm:border-0"
      >
        <header inert={asking || serverWorking} className="shrink-0 border-b border-border bg-card px-4 pb-2 sm:px-5">
          <div className="flex min-h-12 items-center gap-3">
            <h2 id={titleId} className="shrink-0 text-ui font-semibold">
              {t("settings.title")}
            </h2>
            <p
              className="min-w-0 flex-1 truncate border-l border-border pl-3 text-ui-sm text-muted-foreground"
              title={workspace}
            >
              {name ? t("settings.workspaceName", { name }) : workspace}
            </p>
            <div data-pane-chrome="" className="shrink-0">
              <PaneAction ghost icon={X} onClick={requestClose}>
                {t("settings.close")}
              </PaneAction>
            </div>
          </div>
          <SearchField
            label={t("settings.filter")}
            quietFocus={Boolean(initialQuery) || !window.matchMedia?.("(pointer: coarse)").matches}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={t("settings.searchPlaceholder")}
            className="border border-border pointer-coarse:min-h-11"
          />
        </header>
        <div inert={asking} className="flex min-h-0 flex-1 flex-col">
          <Loaded query={config}>
            {(report) => (
              <>
                <ProjectFileNotice report={report} />
                <Body
                  report={report}
                  query={query}
                  setQuery={setQuery}
                  workspace={workspace}
                  serverWorking={serverWorking}
                  onServerWorking={setServerWorking}
                  section={section}
                  onSection={onSection}
                />
              </>
            )}
          </Loaded>
        </div>
        {asking && <hr className="shrink-0 border-border" />}
        {asking && (
          <div
            ref={question}
            role="alertdialog"
            aria-modal="true"
            aria-labelledby={promptId}
            className="max-h-[55%] shrink-0 space-y-2 overflow-y-auto bg-popover px-5 py-3 text-sm max-sm:px-4"
          >
            <div className="flex items-center justify-between gap-2">
              <p id={promptId} className="text-ui font-medium">
                {t("settings.pending.closeTitle")}
              </p>
              <div data-pane-chrome="">
                <PaneAction ghost icon={X} onClick={continueEditing}>
                  {t("settings.pending.continueEditing")}
                </PaneAction>
              </div>
            </div>
            <p className="text-muted-foreground">{t("settings.pending.target", { workspace })}</p>
            <PendingSettingNames changes={pending.changes} />
            <PaneActions align="end" words="all">
              <PaneAction
                key="discard"
                icon={Trash2}
                onClick={() => {
                  pendingSettings.discard();
                  setAsking(false);
                  onClose();
                }}
              >
                {t("settings.pending.discard")}
              </PaneAction>
              <PaneAction
                key="keep"
                icon={X}
                autoFocus
                onClick={() => {
                  setAsking(false);
                  onClose();
                }}
              >
                {t("settings.pending.keep")}
              </PaneAction>
              <PaneAction
                key="restart"
                icon={RotateCw}
                primary
                onClick={() => {
                  setAsking(false);
                  setCloseWhenApplied(true);
                  setStart((count) => count + 1);
                }}
              >
                {t("settings.pending.restartNow")}
              </PaneAction>
            </PaneActions>
          </div>
        )}
        <SettingsRestartBar
          workspace={workspace}
          start={start || undefined}
          hidden={asking || serverWorking}
          onApplied={() => {
            if (!closeWhenApplied) return;
            setCloseWhenApplied(false);
            onClose();
          }}
        />
      </div>
    </div>
  );
}

type BodyProps = {
  report: SchemaConfigReport;
  query: string;
  setQuery: (query: string) => void;
  workspace: string;
  serverWorking: boolean;
  onServerWorking: (working: boolean) => void;
  section: string | null;
  onSection: (section: string) => void;
};

function Body({ report, query, setQuery, workspace, serverWorking, onServerWorking, section, onSection }: BodyProps) {
  const plugins = usePlugins();
  const navigation = useNavigation();
  const info = useInfo();
  const expert = useExpert().data?.expert === true;
  const { changes } = usePendingSettings();
  // Deprecated settings are never shown: hz migrates them, and doctor names the fix when one is still set.
  const listed = report.settings.filter((setting) => {
    const schema = setting.json_schema as JsonSchema | null | undefined;
    // MCP has a dedicated switch and token management; its schema row would offer the same switch twice.
    return (
      !(setting.section === "hz" && setting.key === "mcp_http") &&
      !schema?.deprecated &&
      !schema?.["x-hidden"] &&
      (expert || !schema?.["x-expert"])
    );
  });
  const groups = [...new Set(listed.map((setting) => group(setting.section)))];
  const settings = listed.filter(settingVisibility(report.settings, changes, expert));
  const nav = settingsNav(groups, loadedPlugins(plugins), navigation.data ?? []);
  const connector =
    section === WEB_SEARCH
      ? nav.connectors.find(takesSearchKey)
      : nav.connectors.find((entry) => entry.id === section || entry.groups.includes(section ?? ""));
  // The link to the key of the search service, on a Mac without one: the search offers the plugin.
  const missing = section === WEB_SEARCH && !connector && !nav.loading;
  const offer = useEffectEvent(() => {
    setQuery(t("settings.found.webSearch"));
    onSection("");
  });
  useEffect(() => {
    if (missing) offer();
  }, [missing]);
  // A connector's own page is part of Connectors; a section nobody knows (yet: the plugin list may still load) is the
  // first page's.
  const current = connector ? CONNECTORS : section ? (resolvePage(section, nav.pages) ?? "appearance") : "";
  const page = nav.pages.find((entry) => entry.id === current);
  const needle = query.trim().toLowerCase();
  const found = useFoundConnectors(needle, nav.connectors, nav.loading, settings);
  const [aim, setAim] = useState<Aim>({});
  const content = useRef<HTMLDivElement>(null);
  const destination = (setting: SchemaSettingInfo) =>
    nav.connectors.find((entry) => entry.groups.includes(group(setting.section))) ??
    settingPage(setting.section, setting.key, nav.pages);
  const matching = needle
    ? settings.filter((s) =>
        matchesSettings(
          needle,
          `${s.section}.${s.key} ${s.section_title ?? ""} ${s.json_schema?.title ?? ""} ${s.description} ${destination(s)?.title ?? ""}`,
        ),
      )
    : settings.filter((s) => settingPage(s.section, s.key, nav.pages)?.id === current);
  // Custom pages can also be found by the words of their controls that are not in the settings schema.
  const pageHits = needle
    ? nav.pages.filter((entry) => matchesSettings(needle, `${entry.title} ${entry.keywords ?? ""}`))
    : [];
  const searching = Boolean(needle);
  useLayoutEffect(() => {
    const pane = content.current;
    if (!pane) return;
    pane.scrollTop = 0;
    if (searching) return;
    if (!aim.setting) {
      if (current && document.activeElement === document.body) pane.focus({ preventScroll: true });
      return;
    }
    const row = [...pane.querySelectorAll<HTMLElement>("[data-setting]")].find(
      (item) => item.dataset.setting === aim.setting,
    );
    if (row) {
      row.scrollIntoView?.({ block: "nearest" });
      row.focus({ preventScroll: true });
    } else pane.focus({ preventScroll: true });
  }, [aim, current, searching]);
  const go = (id: string, aim: Aim = {}) => {
    setQuery("");
    setAim(aim);
    onSection(id);
  };
  const header = page && (
    <ModuleHeader
      title={page.title}
      mark={page.mark}
      plugin={page.plugin}
      provider={page.provider}
      version={info.data?.version}
      onOpen={() => go(PLUGINS)}
    />
  );
  return (
    <div className="flex min-h-0 flex-1 max-sm:flex-col">
      {!serverWorking && <SettingsNavigation current={current} pages={nav.pages} onOpen={go} searching={searching} />}
      <div
        ref={content}
        tabIndex={-1}
        data-settings-content
        className={cn(
          "min-w-0 flex-1 overflow-y-auto [overflow-wrap:anywhere] px-4 py-4 sm:px-6 sm:py-5",
          current && "sm:border-l sm:border-border",
        )}
      >
        {needle ? (
          <>
            <SettingsFound found={found} onOpen={go} />
            {pageHits.length > 0 && (
              <section aria-label={t("settings.pages")} className="mb-4">
                <h3 className="mb-1 text-ui font-medium">{t("settings.pages")}</h3>
                <ul className="flex flex-wrap gap-2">
                  {pageHits.map((hit) => (
                    <li key={hit.id}>
                      <Button variant="outline" size="sm" onClick={() => go(hit.id)}>
                        <hit.icon aria-hidden />
                        {hit.title}
                      </Button>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {(matching.length > 0 || (!found.looking && pageHits.length + found.count === 0)) && (
              <Sections
                settings={matching}
                heading={t("settings.results")}
                empty={t("settings.none")}
                onOpen={go}
                location={(setting) => {
                  const page = destination(setting);
                  return page
                    ? { title: page.title, open: () => go(page.id, { setting: `${setting.section}.${setting.key}` }) }
                    : undefined;
                }}
              />
            )}
          </>
        ) : !page ? (
          <SettingsOverview pages={nav.pages} onOpen={go} />
        ) : current === PLUGINS ? (
          <>
            <p className="mb-3 text-sm text-muted-foreground">{t("settings.pluginsLead")}</p>
            <PluginsSection find={aim.find} />
          </>
        ) : current === FILES ? (
          <>
            <Files report={report} />
            <div className="mt-8">
              <Sections settings={matching} heading={t("settings.folders")} />
            </div>
          </>
        ) : current === FROM_CLAUDE ? (
          <FromClaudeSection>
            <ScheduledTasks />
          </FromClaudeSection>
        ) : current === CONNECTORS ? (
          <ConnectorsSection
            connectors={nav.connectors}
            workspace={workspace}
            loading={nav.loading}
            open={connector}
            settings={settings}
            find={aim.find}
            onOpen={go}
            renderSettings={(settings, heading) => <Sections settings={settings} heading={heading} />}
          />
        ) : (
          <>
            {current === "appearance" && (
              <>
                <h3 className="text-ui font-semibold">{page.title}</h3>
                <p className="mt-1 text-ui-sm text-muted-foreground">{t("settings.scope.appearance", { workspace })}</p>
                <ModeRow />
                <ThemePreviews />
                <div className="mt-6">
                  <SoundSettings />
                </div>
                <details className="mt-4 rounded-lg border border-border p-3">
                  <summary className="cursor-pointer text-ui font-medium">{t("settings.visualization")}</summary>
                  <div className="mt-3">
                    <VisualizationSettings />
                  </div>
                </details>
              </>
            )}
            {current === "ai" && (
              <>
                <AiAccessSetting setUp={aim.ai} />
                <AiSettings settings={matching} />
              </>
            )}
            {current === "notifications" && (
              <>
                <ScopeHeading title={t("settings.scope.device")} />
                <NotificationSettings />
                <ScopeHeading title={workspace} className="mt-6" />
              </>
            )}
            {current === "browser" && <BrowserSettings />}
            {current === "web-server" && (
              <WebServerSettings workspace={workspace} working={serverWorking} onWorkingChange={onServerWorking} />
            )}
            {current === "mcp" && <McpSettings />}
            {current === "workspaces" && <WorkspacesSettings />}
            {current === "daemon" && (
              <>
                {header}
                <DaemonSettings />
              </>
            )}
            {current === "system" && (
              <section aria-label={t("settings.advanced")} className="mb-4 rounded-lg border border-border p-3">
                <h3 className="mb-2 text-ui font-medium">{t("settings.advanced")}</h3>
                <ExpertRow />
              </section>
            )}
            {current !== "ai" &&
              (matching.length > 0 ||
                !["appearance", "ai", "notifications", "browser", "daemon", "web-server", "mcp", "workspaces"].includes(
                  current,
                )) && (
                <div className={current === "daemon" ? "mt-8" : undefined}>
                  <Sections
                    settings={matching}
                    onOpen={go}
                    heading={current === "daemon" ? t("daemon.configuration") : page.title}
                    header={
                      ["appearance", "ai", "notifications", "browser", "daemon"].includes(current) ? undefined : header
                    }
                    summary={
                      page.status ??
                      (page.plugin?.summary ? plainSummary(page.plugin.summary) : page.lead && t(page.lead))
                    }
                  />
                </div>
              )}
            {current === "notifications" && <ChatChannelSettings />}
            {current === "notifications" && <PushSettings />}
            <ViewSlot slot="settings" section={page.module ?? current} />
            {(page.module || TOGGLES[current]) && (
              <>
                <ContributionControls module={page.module ?? TOGGLES[current] ?? ""} />
                <ContributionToggles module={page.module ?? TOGGLES[current] ?? ""} />
              </>
            )}
            <SaveOnClickSettings plugin={page.plugin?.distribution} title={page.title} />
          </>
        )}
      </div>
    </div>
  );
}

/** Settings of the core that stand where people look for them, under a heading of their own and not of the contracts. */
const OWN_HEADINGS: readonly { id: string; title: MessageKey; keys: readonly string[] }[] = [
  { id: WEB_SEARCH, title: "settings.found.webSearch", keys: WEB_SEARCH_SETTINGS },
  { id: "heinzel.night", title: "settings.found.night", keys: NIGHT_SETTINGS },
  { id: "heinzel.skills", title: "settings.found.skills", keys: SKILL_SETTINGS },
];

/** The module whose contributions a page can show in the app (`hz system ui show|hide`). */
const TOGGLES: Record<string, string> = { you: "org", daemon: "system" };

function SuggestSetup({ onOpen }: { onOpen: (section: string) => void }) {
  const { data } = usePointAnswer();
  if (!data || data.ready || !data.settings || !data.tracker) return null;
  const section = data.settings;
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2">
      <p role="status" className="text-sm">
        {data.reason}
      </p>
      <Button type="button" className="pointer-coarse:min-h-11" onClick={() => onOpen(section)}>
        {t("point.setup", { tracker: data.tracker })}
      </Button>
    </div>
  );
}

function Sections({
  settings,
  heading,
  summary,
  header,
  onOpen,
  location,
  empty = t("settings.nothingHere"),
}: {
  settings: SchemaSettingInfo[];
  onOpen?: (section: string) => void;
  location?: (setting: SchemaSettingInfo) => { title: string; open: () => void } | undefined;
  heading: string;
  summary?: string;
  /** The module's header line (name, kinds, provenance); without it, the heading alone. */
  header?: ReactNode;
  /** What an empty list says: a page without settings is not a search without matches. */
  empty?: string;
}) {
  const part = ({ section, key }: SchemaSettingInfo) =>
    OWN_HEADINGS.find((own) => own.keys.includes(`${section}.${key}`))?.id ?? STANDS_IN[`${section}.${key}`] ?? section;
  // A guest from another section doesn't move the section it stands in: that one keeps its place.
  const guest = ({ section, key }: SchemaSettingInfo) => `${section}.${key}` in STANDS_IN;
  const sections = [...new Set([...settings.filter((each) => !guest(each)), ...settings.filter(guest)].map(part))];
  return (
    <>
      {header ?? <h3 className="mb-2 text-ui font-medium">{heading}</h3>}
      {summary && <p className="-mt-1 mb-2 text-sm text-muted-foreground">{summary}</p>}
      {settings.length === 0 && <p className="text-sm text-muted-foreground">{empty}</p>}
      {sections.map((section) => {
        const own = OWN_HEADINGS.find(({ id }) => id === section);
        const sectionTitle =
          own !== undefined ? t(own.title) : settings.find((setting) => setting.section === section)?.section_title;
        // Some modules use their TOML section path (for example `[system.runner]`) as a placeholder title.
        // It is configuration syntax, not useful UI copy; derive a human-readable heading instead.
        const isRawMarker = sectionTitle === `[${section}]`;
        const title = !sectionTitle || isRawMarker ? inWords(section.split(".").at(-1) ?? section) : sectionTitle;
        return (
          <section key={section} aria-label={title} className="mt-4">
            {(sections.length > 1 || title !== heading) && (
              <h4 className="mb-1 text-ui-sm text-muted-foreground">{title}</h4>
            )}
            {section === "suggest" && onOpen && settings.some((s) => s.section === section && s.key === "tracker") && (
              <SuggestSetup onOpen={onOpen} />
            )}
            <ul>
              {settings
                .filter((setting) => part(setting) === section)
                .map((setting) => (
                  <Row key={setting.key} setting={setting} location={location?.(setting)} />
                ))}
            </ul>
          </section>
        );
      })}
    </>
  );
}

/** One compact settings row: label (and a line of help) on the left, its control on the right. */
function SettingRow({ id, label, children }: { id: string; label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-border/70 py-3">
      <p id={id} className="text-ui">
        {label}
      </p>
      <div className="max-w-full [&_[role=radio]]:min-w-11">{children}</div>
    </div>
  );
}

function ModeRow() {
  const id = useId();
  const [mode, setMode] = useMode();
  const segments: Segment<Mode>[] = [
    { value: "system", icon: Monitor, label: t("settings.system") },
    { value: "light", icon: Sun, label: t("settings.light") },
    { value: "dark", icon: Moon, label: t("settings.dark") },
  ];
  return (
    <SettingRow id={id} label={t("settings.mode")}>
      <SegmentedControl
        legend={t("settings.mode")}
        labelledBy={id}
        segments={segments}
        value={mode}
        onSelect={setMode}
        selectOnArrow
        byWords
      />
    </SettingRow>
  );
}

/** `hz system expert on|off` (ADR 0041): which screens and commands are listed; every one still works. */
function ExpertRow() {
  const expert = useExpert();
  const change = useSetExpert();
  const labelId = useId();
  const on = expert.data?.expert ?? false;
  return (
    <div className="flex items-start gap-6">
      <div className="min-w-0 flex-1">
        <p id={labelId} className="text-ui">
          {t("settings.expert")}
        </p>
        <p className="mt-0.5 text-sm text-muted-foreground">{on ? t("settings.expertOn") : t("settings.expertOff")}</p>
        {expert.data?.note && (
          <p role="alert" className="mt-1 text-xs text-warn">
            {expert.data.note}
          </p>
        )}
        {change.error && (
          <p role="alert" className="mt-1 text-xs text-bad">
            {t("settings.expertFailed", {
              problem: change.error.message,
            })}
          </p>
        )}
      </div>
      <Switch
        labelledBy={labelId}
        on={on}
        disabled={!expert.data || change.isPending}
        onToggle={() => change.mutate(!on)}
      />
    </div>
  );
}

function Files({ report }: { report: SchemaConfigReport }) {
  const reveal = useRevealConfig();
  // `open -R` selects the file in Finder; elsewhere the folder opens in the file manager.
  const label = report.file_manager === "Finder" ? t("settings.showInFinder") : t("settings.openFolder");
  const revealable = (scope: string): scope is "site" | "user" | "project" =>
    scope === "site" || scope === "user" || scope === "project";
  return (
    <>
      <h3 className="mb-1 text-ui font-medium">{t("settings.filesTitle")}</h3>
      <p className="mb-4 text-sm text-muted-foreground">{t("settings.files")}</p>
      <ul>
        {report.files.map((file) => {
          const scope = file.scope;
          return (
            <li
              key={file.path}
              className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-border/70 py-3 last:border-b-0"
            >
              <div className="min-w-0 flex-1 max-sm:basis-full">
                <p className="text-ui capitalize">{scope}</p>
                <code className="font-mono text-xs break-all text-muted-foreground">{file.path}</code>
              </div>
              <span className="text-xs text-muted-foreground">
                {file.exists ? t("settings.exists") : t("settings.missing")}
              </span>
              {report.can_reveal && revealable(scope) && (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={reveal.isPending}
                  onClick={() => reveal.mutate(scope)}
                  aria-label={`${label}: ${scope}`}
                >
                  <FolderOpen aria-hidden />
                  {label}
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      {(reveal.error || (reveal.data && !reveal.data.opened)) && (
        <p role="alert" className="mt-2 text-xs text-warn">
          {reveal.error?.message ?? reveal.data?.message}
        </p>
      )}
    </>
  );
}
