// Settings as a dialog over the screen, as in Claude: search and sections on the left, one row per setting on the
// right with its control. Every change is `hz system config set|unset` in the user's configuration.

import { FolderOpen, Monitor, Moon, RotateCw, Sun, Trash2, X } from "lucide-react";
import { type ReactNode, useEffect, useEffectEvent, useId, useRef, useState } from "react";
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
import { pendingSentence, SettingsRestartBar } from "./SettingsRestartBar";
import type { JsonSchema } from "./settingSchema";
import {
  CONNECTORS,
  FILES,
  group,
  type Heading,
  inWords,
  loadedPlugins,
  NIGHT_SETTINGS,
  type Page,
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
  const [query, setQuery] = useState(initialQuery);
  const searchRef = useRef<HTMLInputElement>(null);
  const titleId = useId();
  const promptId = useId();
  const pending = usePendingSettings();
  // Closing with changes that wait for a restart asks first: Restart now, Keep for later, or Discard.
  const [asking, setAsking] = useState(false);
  const [start, setStart] = useState(0);
  const [closeWhenApplied, setCloseWhenApplied] = useState(false);
  const unsaved = pending.changes.length > 0 && !pending.saved;
  const requestClose = () => {
    if (unsaved) setAsking(true);
    else onClose();
  };
  const box = useRef<HTMLDivElement>(null);
  usePaneFocus({ open: true, pane: box, onClose: () => (asking ? setAsking(false) : requestClose()) });
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: a click on the backdrop closes it; Escape and the close button do for keyboards
    <div
      className="viewport-overlay fixed z-(--layer-modal) flex items-center justify-center bg-black/50 p-4"
      onMouseDown={requestClose}
    >
      <div
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onMouseDown={(event) => event.stopPropagation()}
        className="flex h-[min(52rem,100%)] w-[min(64rem,100%)] flex-col overflow-hidden rounded-xl border border-border bg-popover shadow-2xl"
      >
        <header className="flex h-12 shrink-0 items-center border-b border-border pr-2 pl-5">
          <h2 id={titleId} className="text-ui font-medium">
            {t("settings.title")}
          </h2>
          <div data-pane-chrome="" className="ml-auto">
            <PaneAction ghost icon={X} onClick={requestClose}>
              {t("settings.close")}
            </PaneAction>
          </div>
        </header>
        <Loaded query={config}>
          {(report) => (
            <>
              <ProjectFileNotice report={report} />
              <Body
                report={report}
                query={query}
                setQuery={setQuery}
                searchRef={searchRef}
                section={section}
                onSection={onSection}
              />
            </>
          )}
        </Loaded>
        {asking && <hr className="shrink-0 border-border" />}
        {asking && (
          <div
            role="alertdialog"
            aria-modal="false"
            aria-labelledby={promptId}
            className="shrink-0 space-y-2 bg-popover px-5 py-3 text-sm max-sm:px-4"
          >
            <p id={promptId} className="text-ui font-medium">
              {t("settings.pending.closeTitle")}
            </p>
            <p className="text-muted-foreground">{pendingSentence(pending.changes)}</p>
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
                autoFocus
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
          start={start || undefined}
          hidden={asking}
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
  searchRef: React.RefObject<HTMLInputElement | null>;
  section: string | null;
  onSection: (section: string) => void;
};

function Body({ report, query, setQuery, searchRef, section, onSection }: BodyProps) {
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
  const current = connector ? CONNECTORS : (resolvePage(section, nav.pages) ?? "appearance");
  const page = nav.pages.find((entry) => entry.id === current) as Page;
  const needle = query.trim().toLowerCase();
  const found = useFoundConnectors(needle, nav.connectors, nav.loading, settings);
  const [aim, setAim] = useState<Aim>({});
  const text = (s: SchemaSettingInfo) =>
    `${s.section}.${s.key} ${s.section_title ?? ""} ${(s.json_schema as JsonSchema | null | undefined)?.title ?? ""} ${s.description}`.toLowerCase();
  const matching = needle
    ? settings.filter((s) => text(s).includes(needle))
    : settings.filter((s) => settingPage(s.section, s.key, nav.pages)?.id === current);
  // Pages found by their name or what is on them (the mode, the AI access, the sound), which aren't schema settings.
  const pageHits = needle
    ? nav.pages.filter((entry) => `${entry.title} ${entry.keywords ?? ""}`.toLowerCase().includes(needle))
    : [];
  const item = (active: boolean) =>
    cn(
      "flex w-full items-center gap-3 rounded-lg px-2.5 py-1.5 text-left text-ui text-foreground/90 transition-colors hover:bg-accent/70 pointer-coarse:min-h-11 [&_svg]:size-(--icon) [&_svg]:shrink-0 [&_svg]:stroke-[1.75] [&_svg]:text-icon",
      active && !needle && "bg-accent text-accent-foreground [&_svg]:text-accent-foreground",
    );
  const go = (id: string, aim: Aim = {}) => {
    setQuery("");
    setAim(aim);
    onSection(id);
  };
  const entry = (entry: Page) => (
    <button
      key={entry.id}
      type="button"
      onClick={() => go(entry.id)}
      aria-current={current === entry.id && !needle ? "page" : undefined}
      className={item(current === entry.id)}
    >
      <entry.icon aria-hidden />
      {entry.title}
    </button>
  );
  const heading = (id: Heading, label: MessageKey, first = false) => (
    <>
      <p className={cn("mb-1 px-2.5 text-ui-sm text-muted-foreground", !first && "mt-4")}>{t(label)}</p>
      {nav.pages.filter((entry) => entry.heading === id).map(entry)}
    </>
  );
  const header = (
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
      <nav
        aria-label={t("settings.title")}
        className="flex w-60 shrink-0 flex-col gap-0.5 overflow-y-auto p-3 max-sm:w-full max-sm:overflow-visible max-sm:border-b max-sm:border-border"
      >
        <label className="mb-2 flex flex-col gap-1 text-sm sm:hidden">
          <span>{t("settings.page")}</span>
          <select
            aria-label={t("settings.page")}
            value={current}
            onChange={(event) => go(event.target.value)}
            className="w-full rounded-lg border border-border bg-input px-2 pr-8 text-ui"
          >
            {(["preferences", "customize", "organisation", "computer"] as const).flatMap((heading) =>
              nav.pages
                .filter((entry) => entry.heading === heading)
                .map((entry) => (
                  <option key={entry.id} value={entry.id}>
                    {entry.title}
                  </option>
                )),
            )}
          </select>
        </label>
        <SearchField
          ref={searchRef}
          label={t("settings.filter")}
          quietFocus
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={t("search.open")}
          // One field on a phone, where they would stand below each other: that page finds its connectors by its own.
          className={cn("mb-3", current === CONNECTORS && !needle && "max-sm:hidden")}
        />
        <div className="max-sm:hidden">
          {heading("preferences", "settings.preferences", true)}
          {heading("customize", "settings.heinzels")}
          {heading("organisation", "settings.organisation")}
          {heading("computer", "settings.thisComputer")}
        </div>
      </nav>
      <div
        key={connector?.id}
        data-settings-content
        className="min-w-0 flex-1 overflow-y-auto [overflow-wrap:anywhere] border-l border-border px-6 pt-5 pb-10 max-sm:border-l-0 max-sm:px-4"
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
              <Sections settings={matching} heading={t("settings.results")} empty={t("settings.none")} onOpen={go} />
            )}
          </>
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
                <ModuleHeader title={page.title} plugin={undefined} version={info.data?.version} onOpen={() => {}} />
                <ModeRow />
                <ThemePreviews />
                <div className="mt-6">
                  <SoundSettings />
                </div>
                <div className="mt-6">
                  <VisualizationSettings />
                </div>
                <div className="mt-6">
                  <ExpertRow />
                </div>
              </>
            )}
            {current === "ai" && (
              <>
                <AiAccessSetting setUp={aim.ai} />
                <AiSettings settings={matching} />
              </>
            )}
            {current === "notifications" && <NotificationSettings />}
            {current === "browser" && <BrowserSettings />}
            {current === "web-server" && <WebServerSettings />}
            {current === "mcp" && <McpSettings />}
            {current === "workspaces" && <WorkspacesSettings />}
            {current === "daemon" && (
              <>
                {header}
                <DaemonSettings />
              </>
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
  empty = t("settings.nothingHere"),
}: {
  settings: SchemaSettingInfo[];
  onOpen?: (section: string) => void;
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
                  <Row key={setting.key} setting={setting} />
                ))}
            </ul>
          </section>
        );
      })}
    </>
  );
}

/** One compact settings row: label (and a line of help) on the left, its control on the right. */
function SettingRow({ label, help, children }: { label: string; help?: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center gap-6 border-b border-border/70 py-3">
      <div className="min-w-0 flex-1">
        <p className="text-ui">{label}</p>
        {help && <p className="mt-0.5 text-sm text-muted-foreground">{help}</p>}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

/** System, light or dark, as three icons. */
function ModeRow() {
  const [mode, setMode] = useMode();
  const options: [Mode, typeof Sun, string][] = [
    ["system", Monitor, t("settings.system")],
    ["light", Sun, t("settings.light")],
    ["dark", Moon, t("settings.dark")],
  ];
  return (
    <SettingRow label={t("settings.mode")}>
      <div role="radiogroup" aria-label={t("settings.mode")} className="flex gap-0.5 rounded-lg bg-muted p-0.5">
        {options.map(([value, Icon, label]) => (
          // biome-ignore lint/a11y/useSemanticElements: a segmented control, announced as the radios of its group
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={mode === value}
            aria-label={label}
            title={label}
            onClick={() => setMode(value)}
            className={cn(
              "flex size-7 items-center justify-center rounded-md transition-colors",
              mode === value ? "bg-accent text-foreground" : "text-muted-foreground hover:text-foreground",
            )}
          >
            <Icon aria-hidden className="size-4" />
          </button>
        ))}
      </div>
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
    <div className="mb-2 flex items-start gap-6 border-b border-border/70 pb-4">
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
