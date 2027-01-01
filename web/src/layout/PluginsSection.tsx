// Settings → Plugins, as in a desktop chat app: "Installed" lists what's installed, "Discover" what can be (first-party
// and community plugins), "Add" installs from a name or a git URL. Installing runs code, so it takes two steps: the
// backend first answers what a spec would install (source, version, publisher, pinned), and only the confirm sends
// that pinned requirement with `confirm=true` (ADR 0047). The app then restarts `hz ui` itself and reloads.
import { useIsFetching, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Download,
  ExternalLink,
  Loader2,
  type LucideIcon,
  Package,
  Palette,
  Plug,
  Plus,
  Power,
  PowerOff,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Trash2,
  Users,
  X,
} from "lucide-react";
import { type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { SchemaPluginCandidate, SchemaPluginChange, SchemaPluginInfo, SchemaPluginOperation } from "@/api/client";
import { api, unwrap } from "@/api/client";
import {
  type PluginChangeRequest,
  pluginIdentity,
  readPluginOperation,
  useChangePlugin,
  usePluginOperation,
  usePluginPreview,
  usePluginSearch,
  usePluginShowcase,
  usePlugins,
  useRefreshPluginSearch,
} from "@/api/queries";
import { Loaded } from "@/components/common";
import { PaneAction } from "@/components/PaneActions";
import type { AppIcon } from "@/components/PluginIcon";
import { PublicMediaLink } from "@/components/public-media-link";
import { Button } from "@/components/ui/button";
import { CodeInput } from "@/components/ui/code-input";
import { SearchField } from "@/components/ui/search-field";
import { type ApplyStepId, ApplySteps, applyWithSteps } from "@/features/runtime/lifecycle/applySteps";
import { RestartApplyError, type RestartObservation } from "@/features/runtime/lifecycle/controller";
import { type MessageKey, t } from "@/i18n";
import {
  type DrivenOperation,
  getRun,
  OperationCancelled,
  type Phase,
  requestDrivenOperation,
  resumeDrivenOperation,
  useOperationRun,
  wasDrivenOperationDismissed,
} from "@/lib/operationRun";
import { shownSource } from "@/lib/shownSource";
import { cn } from "@/lib/utils";
import { PluginsPending } from "./PluginsPending";
import {
  acknowledgePluginRestart,
  acquirePluginChange,
  completePluginRestart,
  forgetPluginRestart,
  pluginActivationBlocksChanges,
  RECEIPT_STORAGE_KEY,
  retainPluginRestart,
  usePluginActivation,
  validRestartObservation,
} from "./pluginActivation";
import { PendingRestartPreview } from "./SettingsRestartBar";
import { displayName } from "./settingsSections";

const LIFECYCLE_WAIT_MS = 3 * 60_000;

async function pollPluginReceipt(
  id: string,
  signal: AbortSignal,
  keepWaiting: (receipt: SchemaPluginOperation) => boolean,
) {
  for (;;) {
    signal.throwIfAborted();
    const receipt = await readPluginOperation(id, signal);
    signal.throwIfAborted();
    if (!keepWaiting(receipt)) return receipt;
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
}

/** A plugin change as the operation dialog shows it: its title and the command it runs. */
function callOf(pending: Pending) {
  const name = pending.action === "add" ? (pending.candidate.distribution ?? pending.candidate.spec) : pending.name;
  const command =
    pending.action === "add"
      ? `hz system plugin add ${pending.candidate.requirement} --confirm`
      : `hz system plugin ${pending.action} ${name}`;
  return {
    path: `/system/plugin/${pending.action}`,
    method: "POST" as const,
    query: {},
    command,
    summary: t(`plugins.dialog.${pending.action}` as MessageKey, { name }),
    read_only: false,
    show_command: true,
  };
}

/** The lines the person agrees to: what runs, that hz restarts and the page reloads, that open work stays. */
function consentOf(pending: Pending): string[] {
  return [
    t(`plugins.consent.${pending.action}` as MessageKey),
    // A plugin may mark small changes as saving on click; the host can't read that before its code loads (ADR 0186).
    ...(pending.action === "add" || pending.action === "enable" ? [t("plugins.consent.saveOnClick")] : []),
    t("plugins.consent.restart"),
    ...(pending.action === "remove" ? [] : [t("plugins.consent.kept")]),
  ];
}

/** The dialog's words for this change while it runs and once it is done. */
function wordsOf(pending: Pending) {
  const name = pending.action === "add" ? (pending.candidate.distribution ?? pending.candidate.spec) : pending.name;
  return {
    runningTitle: t(`plugins.write.${pending.action}` as MessageKey, { name }),
    doneTitle: t(`plugins.doneTitle.${pending.action}` as MessageKey, { name }),
    running: t(`plugins.running.${pending.action}` as MessageKey),
  };
}

/** The plan's words for this change: what is written and what the final check looks for (design 3). */
function labelsOf(pending: Pending): Partial<Record<ApplyStepId, string>> {
  const name = pending.action === "add" ? (pending.candidate.distribution ?? pending.candidate.spec) : pending.name;
  return {
    write: t(`plugins.write.${pending.action}` as MessageKey, { name }),
    check: t(`plugins.check.${pending.action}` as MessageKey),
  };
}

/** Require what the change promised in the plugins hz lists now, read fresh. */
async function checkLoaded(pending: Pending): Promise<void> {
  const plugins = await unwrap(api.GET("/system/plugin/list", { params: { query: { fresh: true } } }));
  const name = pending.action === "add" ? pending.candidate.distribution : pending.name;
  const found = plugins.find((plugin) => plugin.distribution === name || plugin.name === name);
  const ok =
    pending.action === "add"
      ? found !== undefined
      : pending.action === "remove"
        ? found === undefined
        : found !== undefined && found.enabled === (pending.action === "enable");
  if (!ok) throw new Error(t("plugins.checkFailed"));
}

const FINISHING_KEY = "hz.plugin-operation.v1";

/** Keep the dialog's steps across the reload, so it opens again at its final check. */
function saveFinishing(record: { pending: Pending; phases: Phase[] }) {
  try {
    window.sessionStorage.setItem(FINISHING_KEY, JSON.stringify(record));
  } catch {
    // Without storage the reloaded page only lacks the final check's dialog; the change itself is done.
  }
}

function takeFinishing(): { pending: Pending; phases: Phase[] } | null {
  try {
    const text = window.sessionStorage.getItem(FINISHING_KEY);
    window.sessionStorage.removeItem(FINISHING_KEY);
    if (!text) return null;
    const record = JSON.parse(text) as { pending?: Pending; phases?: Phase[] };
    if (!record.pending || !Array.isArray(record.phases)) return null;
    return { pending: record.pending, phases: record.phases };
  } catch {
    return null;
  }
}

function hasFinishing(): boolean {
  try {
    return window.sessionStorage.getItem(FINISHING_KEY) !== null;
  } catch {
    return false;
  }
}

type PluginKind = NonNullable<SchemaPluginInfo["kinds"]>[number];

/** Where the installed copy came from; the homepage in its metadata stands in only when nothing else says, which is
 *  never so for a local or direct install. */
function sourceOf(plugin: Pick<SchemaPluginInfo, "source_url" | "installed_from" | "homepage">): string | null {
  return plugin.source_url ?? plugin.installed_from ?? plugin.homepage ?? null;
}

/** Label the actual source repository; catalog membership and reserved package names establish no provenance. */
export function sourceLabel(
  plugin: Pick<SchemaPluginInfo, "source_url" | "installed_from" | "homepage">,
  privateRepository?: boolean | null,
  sourceUrl?: string | null,
): string {
  const url = sourceUrl ?? sourceOf(plugin);
  // A repository on this machine (`hz system plugin add /path`): its own source, whatever its remote says.
  if (isLocalSource(url)) return t("plugins.localRepository");
  const repository = knownRepository(url);
  if (repository === "heinzel" || repository === "heinzel-plugins") return t("plugins.firstParty");
  if (repository === "heinzel-contrib") return t("plugins.community");
  if (privateRepository === true) return t("plugins.private");
  if (privateRepository === false) return t("plugins.custom");
  return t("plugins.sourceUnknown");
}

/** A path or `file:` URL: a git repository on this machine, never a link. */
function isLocalSource(url: string | null | undefined): boolean {
  return !!url && /^(git\+)?file:|^[/~]/i.test(url);
}

/** Compare complete GitHub repository identities; a similarly prefixed fork is a different source. */
function knownRepository(sourceUrl: string | null | undefined): string | null {
  if (!sourceUrl) return null;
  try {
    const source = new URL(sourceUrl);
    const [owner, repository] = source.pathname.slice(1).toLowerCase().split("/");
    if (
      source.protocol !== "https:" ||
      source.hostname !== "github.com" ||
      source.port ||
      source.username ||
      source.password ||
      owner !== "helmut-hoffer-von-ankershoffen"
    )
      return null;
    const name = repository?.replace(/\.git$/, "");
    return name === "heinzel" || name === "heinzel-plugins" || name === "heinzel-contrib" ? name : null;
  } catch {
    return null;
  }
}

/** The head of a module's page, the same everywhere: its name with the kinds of what it adds on the left, and on
 *  the right, on the same line, where it comes from (First-Party, Community, Private) and its version. */
export function ModuleHeader({
  title,
  plugin,
  version,
  onOpen,
  provider,
  mark: Mark,
}: {
  title: string;
  /** The plugin's own icon before the title. */
  mark?: AppIcon;
  plugin: SchemaPluginInfo | undefined;
  version: string | undefined;
  onOpen: () => void;
  provider?: string | null;
}) {
  return (
    <div className="mb-3">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        {Mark && <Mark aria-hidden className="size-5" />}
        <h3 className="text-ui font-medium">{title}</h3>
        {plugin && <KindBadges plugin={plugin} />}
        <p className="ml-auto flex items-center gap-2 text-ui-sm text-muted-foreground">
          {plugin ? (
            <>
              <Button
                type="button"
                variant="outline"
                onClick={onOpen}
                className="h-auto rounded-md bg-transparent px-1.5 py-0 text-[11px] font-normal hover:bg-accent/60"
                title={t("settings.openPlugin")}
              >
                {sourceLabel(plugin, plugin.private_repository, plugin.source_path ?? sourceOf(plugin))}
              </Button>
              <span className="text-xs tabular-nums">v{plugin.version}</span>
            </>
          ) : provider ? (
            <span title={provider}>{t("plugins.plugin")}</span>
          ) : (
            <>
              <span className="rounded-md border border-border px-1.5 text-[11px]" title={CORE}>
                {t("plugins.firstParty")}
              </span>
              {version && <span className="text-xs tabular-nums">v{version}</span>}
            </>
          )}
        </p>
      </div>
      {plugin ? <RepositoryLine url={sourceOf(plugin)} installed /> : !provider && <RepositoryLine url={CORE} />}
    </div>
  );
}

/** The browsable repository of an install spec: `name @ git+https://host/o/r@ref#subdirectory=d` → its tree. */
export function repositoryOf(spec: string): string | null {
  const match = spec.match(/git\+(https:\/\/[^@#\s]+?)(?:\.git)?(?:@([^#\s]+))?(?:#subdirectory=(\S+))?$/);
  if (!match) return null;
  const [, repo, ref, subdirectory] = match;
  const url = new URL(repo as string);
  url.username = "";
  url.password = "";
  const base = url.toString().replace(/\/$/, "");
  return subdirectory ? `${base}/tree/${ref ?? "main"}/${subdirectory}` : base;
}

const CORE = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel";

/** A catalog entry's repository: the backend's `repository_url`, else derived from the install spec. */
function repositoryOfEntry(entry: {
  name: string;
  source: string;
  install_spec: string;
  repository_url?: string | null;
}): string | null {
  if (entry.repository_url) return entry.repository_url;
  return repositoryOf(entry.install_spec);
}

/** `https://github.com/o/r/tree/main/plugins/x` → `github.com/o/r`: which repository it comes from. */
export function repositoryLabel(url: string): string {
  const { host, pathname } = new URL(url);
  return [host, ...pathname.split("/").filter(Boolean).slice(0, 2)].join("/");
}

/** Where a plugin's code lives, as a link button. */
function sourceLink(url: string | null | undefined, name: string) {
  if (!url || !/^https:\/\//i.test(url)) return null;
  return (
    <PaneAction ghost icon={ExternalLink} href={url} className="text-icon">
      {t("plugins.source", { name })}
    </PaneAction>
  );
}

/** "from github.com/owner/repo", the repository a link; "source unknown" until the backend says. */
function RepositoryLine({ url, installed }: { url: string | null | undefined; installed?: boolean }) {
  // A source that is no https URL (a repository on this machine) is shown as plain text: no link, no URL parsing.
  if (url && !/^https:\/\//i.test(url)) {
    // Before an add the whole path is what the person agrees to; of an installed copy only its folder shows.
    const shown = installed ? shownSource(url) : url.replace(/^git\+/, "");
    return (
      <span className="block text-xs break-all text-muted-foreground" title={shown}>
        {t("plugins.fromPrefix")} {shown}
      </span>
    );
  }
  return url ? (
    <span className="flex min-w-0 items-center gap-1 text-xs text-muted-foreground">
      <span className="min-w-0 truncate" title={url}>
        {t("plugins.fromPrefix")} {repositoryLabel(url)}
      </span>
      <PaneAction ghost icon={ExternalLink} href={url}>
        {t("plugins.openRepository", { repository: repositoryLabel(url) })}
      </PaneAction>
    </span>
  ) : (
    <span className="block text-xs text-muted-foreground">{t("plugins.sourceUnknown")}</span>
  );
}

type Pending =
  | { action: "add"; candidate: SchemaPluginCandidate; operationId: string }
  | { action: "remove" | "enable" | "disable"; name: string };

function request(pending: Pending): PluginChangeRequest {
  switch (pending.action) {
    case "add":
      // A first-party plugin is added by the name asked for; its git requirement is refused as a spec.
      return {
        add: pending.candidate.first_party ? pending.candidate.spec : pending.candidate.requirement,
        operationId: pending.operationId,
      };
    case "remove":
      return { remove: pending.name };
    case "enable":
      return { enable: pending.name };
    case "disable":
      return { disable: pending.name };
  }
}

const RESTART_STORAGE_KEY = "hz.plugin-add-restart.v1";

function saveAddRestart(operationId: string, observation: RestartObservation, acknowledged: boolean) {
  window.sessionStorage.setItem(
    RESTART_STORAGE_KEY,
    JSON.stringify({ operation_id: operationId, observation, acknowledged }),
  );
}

function restoredPluginFlow(): {
  receiptId: string | null;
  restartObservation: RestartObservation | null;
  blocked: boolean;
} {
  try {
    const receiptId = window.sessionStorage.getItem(RECEIPT_STORAGE_KEY);
    const restart = window.sessionStorage.getItem(RESTART_STORAGE_KEY);
    if (!restart) return { receiptId, restartObservation: null, blocked: false };
    const saved: unknown = JSON.parse(restart);
    if (!saved || typeof saved !== "object") return { receiptId, restartObservation: null, blocked: true };
    const record = saved as { operation_id?: unknown; acknowledged?: unknown; observation?: unknown };
    if (
      typeof record.operation_id !== "string" ||
      record.operation_id !== receiptId ||
      record.acknowledged !== true ||
      !validRestartObservation(record.observation)
    )
      return { receiptId, restartObservation: null, blocked: true };
    return { receiptId, restartObservation: record.observation, blocked: false };
  } catch {
    return { receiptId: null, restartObservation: null, blocked: true };
  }
}

/** What a confirmed `add` installs: the backend's answer, shown before anything runs. */
export function CandidateDetails({ candidate }: { candidate: SchemaPluginCandidate }) {
  const rows: [string, string][] = [
    [t("plugins.field.plugin"), candidate.distribution ?? t("plugins.unknown")],
    [t("plugins.field.version"), candidate.version ?? t("plugins.unknown")],
    [t("plugins.field.publisher"), candidate.publisher ?? t("plugins.unknown")],
    [
      t("plugins.field.source"),
      `${sourceLabel({ source_url: candidate.url }, candidate.private)}${candidate.private === true ? `, ${t("plugins.privateRepository")}` : ""}`,
    ],
  ];
  if (candidate.installed_version) rows.push([t("plugins.field.replaces"), candidate.installed_version]);
  const coming = (candidate.needs ?? []).filter(
    (need) => need.required && (need.state === "install" || need.state === "update"),
  );
  return (
    <div className="mt-2 text-xs">
      {candidate.summary && <p className="mb-1 text-muted-foreground">{candidate.summary}</p>}
      <p className="break-words">
        {[
          candidate.distribution ?? t("plugins.unknown"),
          candidate.version ?? t("plugins.unknown"),
          candidate.publisher ?? t("plugins.unknown"),
          sourceLabel({ source_url: candidate.url }, candidate.private),
          ...(candidate.installed_version ? [`${t("plugins.field.replaces")} ${candidate.installed_version}`] : []),
        ].join(" · ")}
      </p>
      {/* Said before it starts: the plugins it installs with this one, and those it only offers. */}
      {candidate.also && (
        <div className="mt-1" data-testid="plugin-also">
          <p className="font-medium">{candidate.also}</p>
          {coming.length > 0 && (
            <ul className="mt-0.5 list-none" data-testid="plugin-also-installs">
              {coming.map((item) => (
                <li key={item.distribution} className="break-words">
                  {item.version ? `${item.distribution} ${item.version}` : item.distribution}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <details className="mt-1">
        <summary className="cursor-pointer text-muted-foreground">{t("plugins.sourceDetails")}</summary>
        <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
          {rows.map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="break-all">{value}</dd>
            </div>
          ))}
        </dl>
        {candidate.url && <RepositoryLine url={candidate.url} />}
        <code className="mt-1 block font-mono break-all text-muted-foreground">{candidate.requirement}</code>
      </details>
      {candidate.warnings.map((warning) => (
        <p key={warning} className="mt-1 text-warn">
          {warning}
        </p>
      ))}
    </div>
  );
}

/** Where a plugin's confirmation opens: under its own row, focused and scrolled into view when it appears. */
type Slot = { key: string; node: ReactNode };

function InlineSlot({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    element.focus({ preventScroll: true });
    element.scrollIntoView?.({ block: "nearest" });
  }, []);
  return (
    <div ref={ref} tabIndex={-1} data-plugin-confirm className="pb-3 outline-none">
      {children}
    </div>
  );
}

export function PluginsSection({
  reload,
  restartInterval,
  find = "",
}: {
  reload?: () => void;
  restartInterval?: number;
  /** What to look for among the plugins that can be added, from the first look on. */
  find?: string;
} = {}) {
  const client = useQueryClient();
  const [tab, setTabState] = useState<"yours" | "discover">(() =>
    find || new URLSearchParams(window.location.search).get("plugins") === "discover" ? "discover" : "yours",
  );
  // The tab lives in the address too, so a reload (Restart and apply) returns to the tab the person was on.
  const setTab = (next: "yours" | "discover") => {
    setTabState(next);
    const address = new URL(window.location.href);
    if (next === "discover") address.searchParams.set("plugins", "discover");
    else address.searchParams.delete("plugins");
    window.history.replaceState(window.history.state, "", `${address.pathname}${address.search}${address.hash}`);
  };
  const [query, setQuery] = useState(find);
  const refresh = useRefreshPluginSearch();
  const queryClient = useQueryClient();
  const searchFetching = useIsFetching({ queryKey: ["system", "plugin", "search", query] }) > 0;
  const searchState = queryClient.getQueryState(["system", "plugin", "search", query]);
  const refreshing = refresh.isPending || searchFetching;
  const refreshFailed =
    searchState?.status === "error" ||
    (refresh.isError && refresh.variables === query && refresh.submittedAt >= (searchState?.dataUpdatedAt ?? 0));
  const [adding, setAdding] = useState(false);
  const [spec, setSpec] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [anchor, setAnchor] = useState<string | null>(null);
  const [restored] = useState(restoredPluginFlow);
  const [receiptId, setReceiptId] = useState<string | null>(restored.receiptId);
  const [restartObservation, setRestartObservation] = useState<RestartObservation | null>(restored.restartObservation);
  const [restartBlocked, setRestartBlocked] = useState(restored.blocked);
  const operation = usePluginOperation(receiptId);
  const [resolveArmed, setResolveArmed] = useState(false);
  const pluginRestartRequired = useRef(false);
  const completed = useRef<SchemaPluginChange | null>(null);
  const attempted = useRef(false);
  const preview = usePluginPreview();
  const change = useChangePlugin();
  const activation = usePluginActivation();
  const changeBusy = pending !== null || receiptId !== null || restartBlocked || preview.isPending || change.isPending;
  const resolveReceipt = () => {
    if (!resolveArmed) {
      setResolveArmed(true);
      return;
    }
    try {
      window.sessionStorage.removeItem(RECEIPT_STORAGE_KEY);
      window.sessionStorage.removeItem(RESTART_STORAGE_KEY);
      setReceiptId(null);
      setRestartObservation(null);
      setRestartBlocked(false);
      setPending(null);
      setResolveArmed(false);
    } catch {
      setResolveArmed(true);
    }
  };
  useEffect(() => {
    const saved = operation.data;
    if (!saved) return;
    const candidate = saved.result?.candidate ?? saved.candidate;
    setPending({ action: "add", candidate, operationId: saved.operation_id });
    if (saved.status === "completed" && saved.result) {
      completed.current = saved.result;
      pluginRestartRequired.current = saved.result.restart_required;
    }
  }, [operation.data]);
  const tabClass = (active: boolean) =>
    cn(
      "rounded-lg px-3 py-1 text-sm transition-colors hover:bg-accent/70",
      active ? "bg-accent text-foreground" : "text-muted-foreground",
    );
  const show = (value: string, rowKey: string | null = null) => {
    if (changeBusy || pluginActivationBlocksChanges()) return;
    change.reset();
    completed.current = null;
    attempted.current = false;
    try {
      window.sessionStorage.removeItem(RECEIPT_STORAGE_KEY);
      window.sessionStorage.removeItem(RESTART_STORAGE_KEY);
    } catch {
      // Confirmation fails closed if this tab cannot persist the next receipt before sending the request.
    }
    setReceiptId(null);
    setRestartObservation(null);
    setAnchor(rowKey);
    preview.mutate(value, {
      onSuccess: (answer) => {
        if (answer.candidate && answer.operation_id) {
          setReceiptId(answer.operation_id);
          setPending({ action: "add", candidate: answer.candidate, operationId: answer.operation_id });
        }
      },
    });
  };
  const ask = (value: Pending, rowKey: string | null = null) => {
    if (changeBusy || pluginActivationBlocksChanges()) return;
    setAnchor(rowKey);
    change.reset();
    completed.current = null;
    attempted.current = false;
    preview.reset();
    setPending(value);
  };
  const confirm = async (
    value: Pending,
    signal: AbortSignal,
    heard: (phase: Phase) => void,
    cancellable: (cancel?: () => void) => void,
  ) => {
    if (pluginActivationBlocksChanges()) throw new Error(t("pluginsPending.restartRequired"));
    if (completed.current) return completed.current.restart_required;
    if (attempted.current) throw new Error(t("plugins.resultUnknown"));
    const operation = request(value);
    let answer: SchemaPluginChange | undefined;
    if ("add" in operation) {
      if (!operation.operationId) throw new Error(t("plugins.receiptStorageUnavailable"));
      try {
        window.sessionStorage.setItem(RECEIPT_STORAGE_KEY, operation.operationId);
      } catch {
        throw new Error(t("plugins.receiptStorageUnavailable"));
      }
      if (receiptId !== operation.operationId) setReceiptId(operation.operationId);
      const cancel = new AbortController();
      const deadline = AbortSignal.timeout(LIFECYCLE_WAIT_MS);
      const waitSignal = AbortSignal.any([signal, cancel.signal, deadline]);
      const setDetail = (id: string, label: MessageKey) => heard({ id, label: t(label), state: "running" });
      cancellable(() => cancel.abort(new OperationCancelled()));
      let status: SchemaPluginOperation;
      try {
        status = await pollPluginReceipt(operation.operationId, waitSignal, (receipt) => {
          if (receipt.status !== "previewed" || !receipt.lifecycle_busy) return false;
          setDetail("lifecycle", "plugins.waitingForLifecycle");
          return true;
        });
      } catch (error) {
        if (cancel.signal.aborted) {
          window.sessionStorage.removeItem(RECEIPT_STORAGE_KEY);
          throw cancel.signal.reason;
        }
        if (deadline.aborted) throw new Error(t("plugins.lifecycleWaitExpired"));
        throw error;
      } finally {
        cancellable();
      }
      if (status.status === "running" || status.status === "unknown") {
        attempted.current = true;
        client.setQueryData(["system", "plugin", "operation", operation.operationId], status);
        throw new Error(t(status.status === "running" ? "plugins.operationRunning" : "plugins.operationUnknown"));
      }
      if (status.status === "completed" && status.result) {
        completed.current = status.result;
        pluginRestartRequired.current = status.result.restart_required;
        return status.result.restart_required;
      }
      attempted.current = true;
      try {
        answer = await change.mutateAsync({ ...operation, signal, onPhase: heard });
      } catch (error) {
        setDetail("receipt", "plugins.checkingReceipt");
        let lastStatus: SchemaPluginOperation["status"] | undefined;
        const observation = await pollPluginReceipt(
          operation.operationId,
          AbortSignal.any([signal, AbortSignal.timeout(15_000)]),
          (receipt) => {
            lastStatus = receipt.status;
            client.setQueryData(["system", "plugin", "operation", operation.operationId], receipt);
            return receipt.status === "running";
          },
        ).catch(() => null);
        if (observation?.status === "completed" && observation.result) answer = observation.result;
        else {
          if (lastStatus === "running") throw new Error(t("plugins.operationRunning"));
          if (lastStatus !== "unknown") setRestartBlocked(true);
          throw error;
        }
      }
    }
    // A lost removal response is also uncertain. Require a fresh, explicit choice after status reconciliation.
    if ("remove" in operation) attempted.current = true;
    // The change's own steps (installing, checking, each plugin it needs, recording) join the dialog's list.
    if (!("add" in operation)) answer = await change.mutateAsync({ ...operation, signal, onPhase: heard });
    if (!answer?.done) throw new Error(t("plugins.notCompleted"));
    completed.current = answer;
    pluginRestartRequired.current = answer.restart_required;
    return answer.restart_required;
  };
  const actionText = (action: Pending["action"]) =>
    ({
      add: t("plugins.install"),
      remove: t("plugins.remove"),
      enable: t("plugins.enable"),
      disable: t("plugins.disable"),
    })[action];
  const restartRef = useRef(restartObservation);
  restartRef.current = restartObservation;
  const opened = useRef<Pending | null>(null);
  const finished = useRef(false);
  /** The one confirmation and the whole progress of a plugin change, in the operation dialog (ADR 0056). */
  const drive = (value: Pending): DrivenOperation => ({
    ...(value.action === "add" ? { identity: `plugin-add:${value.operationId}` } : {}),
    consent: consentOf(value),
    ...wordsOf(value),
    details: (
      <>
        {value.action === "add" && <CandidateDetails candidate={value.candidate} />}
        <PendingRestartPreview conditional />
      </>
    ),
    action: actionText(value.action),
    destructive: value.action === "remove",
    run: async (report, cancellable) => {
      const steps = new ApplySteps(report, labelsOf(value));
      const resume = value.action === "add" ? (restartRef.current ?? undefined) : undefined;
      const release = acquirePluginChange(resume);
      if (release === null) throw new Error(t("pluginsPending.restartRequired"));
      try {
        await applyWithSteps(
          {
            change: (signal, heard) => confirm(value, signal, heard, cancellable),
            resume,
            options: {
              ...(value.action === "add" || value.action === "remove" ? { preserveTimeout: 20 * 60_000 } : {}),
              ...(restartInterval ? { interval: restartInterval } : {}),
              ...(value.action === "add"
                ? {
                    onObservation: (observation: RestartObservation) => {
                      saveAddRestart(value.operationId, observation, false);
                      setRestartObservation(observation);
                    },
                    onAcknowledged: (observation: RestartObservation) =>
                      saveAddRestart(value.operationId, observation, true),
                  }
                : { onObservation: retainPluginRestart, onAcknowledged: acknowledgePluginRestart }),
            },
          },
          steps,
        );
      } catch (error) {
        if (error instanceof RestartApplyError && error.kind === "stale") {
          if (value.action === "add") {
            try {
              window.sessionStorage.removeItem(RESTART_STORAGE_KEY);
            } catch {
              // A kept observation is observed again on the next attempt; installing is never repeated.
            }
            setRestartObservation(null);
          } else forgetPluginRestart();
        }
        throw error;
      } finally {
        steps.stop();
        release();
      }
      finished.current = true;
      if (value.action === "add") {
        try {
          window.sessionStorage.removeItem(RECEIPT_STORAGE_KEY);
          window.sessionStorage.removeItem(RESTART_STORAGE_KEY);
          setReceiptId(null);
          setRestartObservation(null);
          setRestartBlocked(false);
        } catch {
          // Keeping the receipt is safe; the next visit will read the completed result.
        }
      } else completePluginRestart();
      setPending(null);
      if (value.action === "add") setTab("yours");
      setAdding(false);
      setSpec("");
      if (pluginRestartRequired.current) {
        steps.mark("reload", "running");
        // The dialog opens again after the reload at its final check, with every step it took so far.
        saveFinishing({ pending: value, phases: steps.list() });
        (reload ?? (() => window.location.reload()))();
        return;
      }
      steps.mark("check", "running");
      try {
        await checkLoaded(value);
      } catch (error) {
        steps.mark("check", "failed", error instanceof Error ? error.message : String(error));
        throw error;
      }
      steps.mark("check", "done");
    },
  });
  const run = useOperationRun();
  // Only a record present at mount belongs to a previous page. A record saved by this page awaits its reload.
  const finishingFromPreviousPage = useRef(hasFinishing());
  // Keep the saved final check until the dialog is free, including while a restart outcome is unconfirmed.
  // biome-ignore lint/correctness/useExhaustiveDependencies: resume when the dialog becomes available
  useEffect(() => {
    if (!finishingFromPreviousPage.current) return;
    // Read the store at effect time: another entry point can change it after this render.
    const currentRun = getRun();
    if (currentRun.stage !== "idle") return;
    finishingFromPreviousPage.current = false;
    const finishing = takeFinishing();
    if (!finishing) return;
    const { pending: value, phases } = finishing;
    void resumeDrivenOperation(callOf(value), {
      consent: consentOf(value),
      ...wordsOf(value),
      action: actionText(value.action),
      run: async (report) => {
        const steps = new ApplySteps(report, labelsOf(value), phases);
        steps.mark("reload", "done");
        steps.mark("check", "running");
        try {
          await checkLoaded(value);
        } catch (error) {
          steps.mark("check", "failed", error instanceof Error ? error.message : String(error));
          throw error;
        }
        steps.mark("check", "done");
      },
    });
  }, [run]);
  const operationStatus = pending?.action === "add" ? operation.data?.status : undefined;
  // A plugin change asks once, in the dialog that then shows its progress: never an inline card, never a second
  // question about the restart it brings.
  useEffect(() => {
    if (!pending) {
      opened.current = null;
      return;
    }
    if (restartBlocked || opened.current) return;
    if (operationStatus === "running" || operationStatus === "unknown") return;
    if (pending.action === "add" && !operation.data) return;
    if (pending.action === "add" && wasDrivenOperationDismissed(`plugin-add:${pending.operationId}`)) {
      setReceiptId(null);
      setRestartObservation(null);
      setPending(null);
      return;
    }
    // A restored receipt may already own the dialog opened by an earlier mount. Remember that ownership so
    // Cancel closes it instead of this mount treating the same receipt as a new deferred request.
    const currentRun = getRun();
    if (
      pending.action === "add" &&
      currentRun.stage !== "idle" &&
      currentRun.driven?.identity === `plugin-add:${pending.operationId}`
    ) {
      opened.current = pending;
      return;
    }
    const call = callOf(pending);
    if (pending.action === "add" && restartObservation) {
      // A confirmed receipt must survive another result until the store actually accepts its resumption.
      if (resumeDrivenOperation(call, drive(pending)) === null) return;
    } else {
      if (!requestDrivenOperation(call, drive(pending))) return;
    }
    opened.current = pending;
    finished.current = false;
  });
  // Cancel (or Close after a failure) ends the change here; the receipt keeps what the server knows.
  useEffect(() => {
    // A preceding effect may have resumed a receipt after this render's idle snapshot.
    // Only clean up if the store is still idle, not when that new operation is running.
    if (run.stage !== "idle" || getRun().stage !== "idle" || !opened.current) return;
    const value = opened.current;
    if (finished.current) return;
    if (value.action === "add" && attempted.current && !completed.current) {
      opened.current = null;
      return;
    }
    if (value.action === "add") {
      setReceiptId(null);
      setRestartObservation(null);
    }
    setPending(null);
  }, [run.stage]);
  const card =
    pending && !restartBlocked && (operationStatus === "running" || operationStatus === "unknown") ? (
      <InlineSlot>
        <div className="mb-4 space-y-2 rounded-xl border border-warn/50 bg-warn/5 p-3 text-sm">
          {operationStatus === "running" ? (
            <p role="status" className="text-xs text-muted-foreground">
              {t("plugins.operationRunning")}
            </p>
          ) : (
            <>
              <p role="alert" className="text-xs text-bad">
                {t("plugins.operationUnknown")}
              </p>
              <p className="text-xs text-muted-foreground">{t("plugins.operationUnknownHelp")}</p>
              <Button size="sm" variant="outline" onClick={resolveReceipt}>
                {resolveArmed ? t("plugins.operationResolveConfirm") : t("plugins.operationResolve")}
              </Button>
            </>
          )}
        </div>
      </InlineSlot>
    ) : null;
  const slot: Slot | null = pending && anchor ? { key: anchor, node: card } : null;
  const activationInProgress = activation.pending || activation.observation !== undefined;
  const frozen = changeBusy || activationInProgress;
  return (
    <>
      {!pending && !receiptId && !restartBlocked && <PluginsPending inline reload={reload} />}
      {restartBlocked && (
        <div className="mb-4 space-y-2 rounded-xl border border-warn/50 bg-warn/5 p-3 text-sm">
          <p role="alert">{t("plugins.operationUnavailable")}</p>
          <p className="text-xs text-muted-foreground">{t("plugins.operationUnknownHelp")}</p>
          <Button size="sm" variant="outline" onClick={resolveReceipt}>
            {resolveArmed ? t("plugins.operationResolveConfirm") : t("plugins.operationResolve")}
          </Button>
        </div>
      )}
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <h3 className="mr-2 text-ui font-medium">{t("plugins.title")}</h3>
        <div role="tablist" className="flex gap-1">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "yours"}
            className={tabClass(tab === "yours")}
            disabled={frozen}
            onClick={() => setTab("yours")}
          >
            {t("plugins.yours")}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "discover"}
            className={tabClass(tab === "discover")}
            disabled={frozen}
            onClick={() => setTab("discover")}
          >
            {t("plugins.discover")}
          </button>
        </div>
        <SearchField
          label={t("plugins.search")}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          disabled={frozen}
          placeholder={t("search.open")}
          className="ml-auto py-1"
          inputClassName="w-36 text-sm"
        />
        {tab === "discover" && (
          <PaneAction
            ghost
            icon={RefreshCw}
            spinning={refreshing}
            refreshFailed={refreshFailed}
            disabled={frozen || refreshing}
            onClick={() => refresh.mutate(query)}
          >
            {t("plugins.refresh")}
          </PaneAction>
        )}
        <Button variant="outline" size="sm" disabled={frozen} onClick={() => setAdding((value) => !value)}>
          <Plus aria-hidden />
          {t("plugins.add")}
        </Button>
      </div>
      <p className="-mt-2 mb-4 text-sm text-muted-foreground">
        {tab === "yours" ? t("plugins.yoursIntro") : t("plugins.discoverIntro")}
      </p>
      {adding && (
        <form
          className="mb-4 flex flex-col gap-2 rounded-xl border border-border p-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (spec.trim()) show(spec.trim());
          }}
        >
          <label htmlFor="plugin-spec" className="text-sm">
            {t("plugins.addLabel")}
          </label>
          <div className="flex gap-2">
            <CodeInput
              id="plugin-spec"
              value={spec}
              onChange={(event) => setSpec(event.target.value)}
              placeholder="git+https://github.com/acme-example/heinzel-acme"
              disabled={frozen}
            />
            <Button type="submit" size="sm" disabled={!spec.trim() || frozen}>
              {preview.isPending ? t("plugins.checking") : t("plugins.install")}
            </Button>
          </div>
        </form>
      )}
      {preview.error && !pending && (
        <p role="alert" className="mb-4 text-sm text-bad">
          {preview.error.message}
        </p>
      )}
      {receiptId && operation.isError && (
        <div className="mb-4 space-y-2 rounded-xl border border-warn/50 bg-warn/5 p-3 text-sm">
          <p role="alert">{t("plugins.operationUnavailable")}</p>
          <p className="text-xs text-muted-foreground">{t("plugins.operationUnknownHelp")}</p>
          <Button size="sm" variant="outline" onClick={resolveReceipt}>
            {resolveArmed ? t("plugins.operationResolveConfirm") : t("plugins.operationResolve")}
          </Button>
        </div>
      )}
      {pending && !slot && card}
      {tab === "yours" ? <Yours query={query} onChange={ask} slot={slot} disabled={frozen} /> : null}
      {tab === "discover" ? (
        <Discover
          query={query}
          onInstall={show}
          slot={slot}
          checking={preview.isPending ? anchor : null}
          disabled={frozen}
        />
      ) : null}
    </>
  );
}

function Yours({
  query,
  onChange,
  slot,
  disabled,
}: {
  query: string;
  onChange: (pending: Pending, rowKey: string) => void;
  slot: Slot | null;
  disabled: boolean;
}) {
  const plugins = usePlugins();
  const catalog = usePluginSearch("");
  const [kind, setKind] = useState<PluginKind | null>(null);
  const known = new Map((catalog.data?.plugins ?? []).map((plugin) => [plugin.name, plugin]));
  const lastSeen = useRef(new Map<string, SchemaPluginInfo>());
  return (
    <Loaded query={plugins}>
      {(list) => {
        // A removal refreshes the list before its restart. The row holds the confirmation, whose restart is cancelled
        // if it unmounts, so the row stays until the page reloads.
        for (const plugin of list) lastSeen.current.set(`yours:${plugin.distribution}`, plugin);
        const leaving = slot ? lastSeen.current.get(slot.key) : undefined;
        const current =
          leaving && !list.some((plugin) => plugin.distribution === leaving.distribution) ? [...list, leaving] : list;
        const shown = current.filter(
          (plugin) =>
            plugin.distribution.toLowerCase().includes(query.toLowerCase()) &&
            (kind === null || (plugin.kinds ?? []).includes(kind)),
        );
        return (
          <>
            <KindFilter kind={kind} onKind={setKind} />
            {shown.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">
                {kind ? t("plugins.noneOfKind") : t("plugins.none")}
              </p>
            ) : (
              <ul className="@container">
                {slot && !shown.some((plugin) => `yours:${plugin.distribution}` === slot.key) && <li>{slot.node}</li>}
                {shown.map((plugin) => {
                  const rowKey = `yours:${plugin.distribution}`;
                  const entry = known.get(plugin.distribution);
                  const url = sourceOf(plugin);
                  const source = sourceLabel(plugin, plugin.private_repository, plugin.source_path ?? url);
                  const enabled = plugin.enabled ?? true;
                  return (
                    <li key={plugin.distribution} className="border-b border-border/70 last:border-b-0">
                      <div className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] items-center gap-3 py-3 @md:flex">
                        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-muted">
                          <Package aria-hidden className="size-(--icon) text-icon" />
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="flex min-w-0 flex-wrap items-center gap-2 text-ui [overflow-wrap:anywhere]">
                            {displayName(
                              plugin.name ?? plugin.distribution.replace(/^heinzel-/, ""),
                              plugin.summary || entry?.description,
                            )}
                            <KindBadges plugin={plugin} />
                          </span>
                          <span className="block truncate text-sm text-muted-foreground">
                            {plugin.error ??
                              (plugin.summary ||
                                entry?.description ||
                                t("plugins.modules", { modules: plugin.modules.join(", ") || "—" }))}
                          </span>
                          <RepositoryLine url={url} installed />
                        </span>
                        {/* Narrow settings panels keep provenance and controls below the name instead of clipping. */}
                        <div className="col-span-2 flex min-w-0 flex-wrap items-center gap-2 @md:contents">
                          <span className="mr-auto flex min-w-0 flex-wrap items-center gap-2 @md:mr-0 @md:shrink-0">
                            {!enabled && (
                              <span className="rounded-md border border-warn/50 px-1.5 text-[11px] text-muted-foreground">
                                {t("plugins.disabled")}
                              </span>
                            )}
                            <span className="rounded-md border border-border px-1.5 text-[11px] text-muted-foreground">
                              {source}
                            </span>
                            <span className={VERSION}>v{plugin.version}</span>
                          </span>
                          {sourceLink(url, plugin.distribution)}
                          <PaneAction
                            ghost
                            icon={enabled ? PowerOff : Power}
                            disabled={disabled}
                            onClick={() =>
                              onChange({ action: enabled ? "disable" : "enable", name: plugin.distribution }, rowKey)
                            }
                            aria-expanded={slot?.key === rowKey}
                            aria-label={t(enabled ? "plugins.disableName" : "plugins.enableName", {
                              name: plugin.distribution,
                            })}
                            title={enabled ? t("plugins.disable") : t("plugins.enable")}
                            className="text-icon"
                          >
                            {enabled ? t("plugins.disable") : t("plugins.enable")}
                          </PaneAction>
                          <PaneAction
                            ghost
                            destructive
                            icon={Trash2}
                            disabled={disabled}
                            onClick={() => onChange({ action: "remove", name: plugin.distribution }, rowKey)}
                            aria-expanded={slot?.key === rowKey}
                            aria-label={t("plugins.removeName", { name: plugin.distribution })}
                            title={t("plugins.remove")}
                          >
                            {t("plugins.remove")}
                          </PaneAction>
                        </div>
                      </div>
                      <PluginGallery
                        spec={installedGallerySpec(plugin)}
                        name={displayName(plugin.name, plugin.summary)}
                        privateSource={plugin.private_repository}
                      />
                      {slot?.key === rowKey && slot.node}
                    </li>
                  );
                })}
              </ul>
            )}
          </>
        );
      }}
    </Loaded>
  );
}

/** The version's column: as wide in every row (Discover's rows keep it empty), so the badges before it line up. */
const VERSION = "w-14 shrink-0 text-right text-xs text-muted-foreground tabular-nums";

const KINDS: { kind: PluginKind; icon: LucideIcon; label: MessageKey }[] = [
  { kind: "connector", icon: Plug, label: "plugins.kind.connector" },
  { kind: "theme", icon: Palette, label: "plugins.kind.theme" },
  { kind: "capability", icon: Sparkles, label: "plugins.kind.capability" },
  { kind: "playbook", icon: BookOpen, label: "plugins.kind.playbook" },
];

/** What exactly a plugin brings of `kind`, in words: "Connector: tracker, documents". */
export function kindDetail(plugin: SchemaPluginInfo, kind: PluginKind): string {
  const names = (values: string[]) => [...new Set(values)].join(", ");
  const what =
    kind === "connector"
      ? names((plugin.capabilities ?? []).map((capability) => capability.split(":").at(-1) ?? capability))
      : kind === "theme"
        ? names(plugin.themes ?? [])
        : kind === "playbook"
          ? names(plugin.playbooks ?? [])
          : names(plugin.modules.map((module) => `hz ${module.replaceAll(".", " ")}`));
  const label = t(KINDS.find((entry) => entry.kind === kind)?.label ?? "plugins.kind.capability");
  return what ? `${label}: ${what}` : label;
}

/** A small badge per kind the plugin is, its tooltip saying what exactly. */
function KindBadges({ plugin }: { plugin: SchemaPluginInfo }) {
  const kinds = plugin.kinds ?? [];
  if (!kinds.length) return null;
  return (
    <span className="flex items-center gap-1">
      {KINDS.filter((entry) => kinds.includes(entry.kind)).map(({ kind, icon: Icon }) => {
        const detail = kindDetail(plugin, kind);
        return (
          <span
            key={kind}
            title={detail}
            className="flex items-center gap-1 rounded-md border border-border px-1.5 py-px text-[11px] text-muted-foreground"
          >
            <Icon aria-hidden className="size-3 text-icon" />
            <span className="sr-only">{detail}</span>
            <span aria-hidden>{t(KINDS.find((entry) => entry.kind === kind)?.label ?? "plugins.kind.capability")}</span>
          </span>
        );
      })}
    </span>
  );
}

/** All, or only the plugins of one kind. */
function KindFilter({ kind, onKind }: { kind: PluginKind | null; onKind: (kind: PluginKind | null) => void }) {
  // One exclusive choice (design/README.md, Choices): radios, the chosen one filled primary, never the hover fill alone.
  const chip = (active: boolean) =>
    cn(
      "flex items-center gap-1.5 rounded-lg border px-2 py-1 text-ui-sm transition-colors [&_svg]:size-3.5",
      active
        ? "border-transparent bg-primary font-medium text-primary-foreground"
        : "border-border text-muted-foreground hover:bg-accent/60 [&_svg]:text-icon",
    );
  return (
    <div role="radiogroup" aria-label={t("plugins.kind.filter")} className="mb-2 flex flex-wrap gap-1.5">
      {/* biome-ignore lint/a11y/useSemanticElements: chips announced as the radios of their group */}
      <button
        type="button"
        role="radio"
        aria-checked={kind === null}
        onClick={() => onKind(null)}
        className={chip(kind === null)}
      >
        {t("plugins.kind.all")}
      </button>
      {KINDS.map(({ kind: value, icon: Icon, label }) => (
        // biome-ignore lint/a11y/useSemanticElements: chips announced as the radios of their group
        <button
          key={value}
          type="button"
          role="radio"
          aria-checked={kind === value}
          onClick={() => onKind(kind === value ? null : value)}
          className={chip(kind === value)}
        >
          <Icon aria-hidden />
          {t(label)}
        </button>
      ))}
    </div>
  );
}

function Discover({
  query,
  onInstall,
  slot,
  checking,
  disabled,
}: {
  query: string;
  onInstall: (spec: string, rowKey: string) => void;
  slot: Slot | null;
  checking: string | null;
  disabled: boolean;
}) {
  const search = usePluginSearch(query);
  const installed = usePlugins();
  return (
    <Loaded query={search}>
      {(result) => {
        const installedNames = installed.data
          ? new Set(installed.data.map((plugin) => pluginIdentity(plugin.distribution)))
          : null;
        // The row being installed holds the confirmation, whose restart is cancelled if it unmounts. It stays until
        // the change is applied, although the plugin is installed now (as Installed keeps a row being removed).
        const available = result.plugins.filter(
          (plugin) =>
            slot?.key === `discover:${plugin.name}` ||
            (installedNames ? !installedNames.has(pluginIdentity(plugin.name)) : !plugin.installed),
        );
        return available.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">
            {query ? t("plugins.noneFound") : t("plugins.haveAll")}
          </p>
        ) : (
          <ul>
            {slot && !available.some((plugin) => `discover:${plugin.name}` === slot.key) && <li>{slot.node}</li>}
            {available.map((plugin) => (
              <li key={plugin.name} className="border-b border-border/70 last:border-b-0">
                <div className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] items-center gap-3 py-3">
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-muted">
                    {plugin.community ? (
                      <Users aria-hidden className="size-(--icon) text-icon" />
                    ) : (
                      <ShieldCheck aria-hidden className="size-(--icon) text-icon" />
                    )}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center gap-2 text-ui">
                      {displayName(plugin.short_name, plugin.description)}
                    </span>
                    <span className="block truncate text-sm text-muted-foreground">{plugin.description}</span>
                    <RepositoryLine url={repositoryOfEntry(plugin)} />
                  </span>
                  <div className="col-span-2 flex min-w-0 flex-wrap items-center gap-2">
                    <span className="rounded-md border border-border px-1.5 text-[11px] text-muted-foreground">
                      {sourceLabel({ source_url: repositoryOfEntry(plugin) }, plugin.private_repository)}
                    </span>
                    <span aria-hidden className={VERSION} />
                    {sourceLink(repositoryOfEntry(plugin), plugin.name)}
                    <PaneAction
                      ghost
                      icon={checking === `discover:${plugin.name}` ? Loader2 : Download}
                      className={
                        checking === `discover:${plugin.name}` ? "[&_svg]:motion-safe:animate-spin" : undefined
                      }
                      disabled={disabled}
                      aria-expanded={slot?.key === `discover:${plugin.name}`}
                      onClick={() => onInstall(plugin.install_spec, `discover:${plugin.name}`)}
                    >
                      {checking === `discover:${plugin.name}` ? t("plugins.checking") : t("plugins.install")}
                    </PaneAction>
                  </div>
                </div>
                <PluginGallery
                  spec={plugin.install_spec}
                  name={displayName(plugin.short_name, plugin.description)}
                  privateSource={plugin.private_repository}
                />
                {slot?.key === `discover:${plugin.name}` && slot.node}
              </li>
            ))}
          </ul>
        );
      }}
    </Loaded>
  );
}

/** Recover an installed source's immutable project path without fetching or loading the plugin. */
export function installedGallerySpec(plugin: SchemaPluginInfo): string | null {
  const source = sourceOf(plugin);
  if (!source) return null;
  try {
    const url = new URL(source);
    if (url.protocol !== "https:" || url.hostname !== "github.com" || url.port || url.username || url.password)
      return null;
    const [owner, repository, tree, revision, ...path] = url.pathname.split("/").filter(Boolean);
    if (!owner || !repository || (tree && tree !== "tree")) return null;
    const identity = `${plugin.distribution} @ git+https://github.com/${owner}/${repository.replace(/\.git$/, "")}`;
    const immutable = /^[a-f0-9]{40}$/.test(plugin.revision ?? "") ? plugin.revision : revision;
    if (immutable) return `${identity}@${immutable}${path.length ? `#subdirectory=${path.join("/")}` : ""}`;
    return identity;
  } catch {
    return null;
  }
}

/** Show public previews by default; unknown source visibility requires opening the gallery. */
export function PluginGallery({
  spec,
  name,
  privateSource,
}: {
  spec: string | null;
  name: string;
  privateSource?: boolean | null;
}) {
  const visibility = privateSource ?? null;
  return <GalleryDisclosure key={JSON.stringify([spec, visibility])} spec={spec} name={name} visibility={visibility} />;
}

function GalleryDisclosure({
  spec,
  name,
  visibility,
}: {
  spec: string | null;
  name: string;
  visibility: boolean | null;
}) {
  const [open, setOpen] = useState(visibility !== null);
  const galleryId = useId();
  return (
    <div className="mt-2 min-w-0">
      <Button
        size="sm"
        variant="ghost"
        aria-expanded={open}
        aria-controls={open ? galleryId : undefined}
        aria-label={t("plugins.screenshotsFor", { name })}
        onClick={() => setOpen((current) => !current)}
      >
        {t("plugins.screenshots")}
      </Button>
      {open && (
        <section
          id={galleryId}
          aria-label={t("plugins.galleryFor", { name })}
          className="mt-2 min-w-0 rounded-lg border border-border bg-muted/30 p-3"
        >
          {visibility === true ? (
            <p className="text-sm text-muted-foreground">{t("plugins.privateGallery")}</p>
          ) : spec ? (
            <GalleryContents key={spec} spec={spec} />
          ) : (
            <p className="text-sm text-muted-foreground">{t("plugins.unknownGallery")}</p>
          )}
        </section>
      )}
    </div>
  );
}

const SWIPE_PX = 40;

function GalleryContents({ spec }: { spec: string }) {
  const query = usePluginShowcase(spec);
  const [selected, setSelected] = useState<number | null>(null);
  const [preview, setPreview] = useState(0);
  const swipeStart = useRef<number | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const open = selected !== null;
  useLayoutEffect(() => {
    const element = dialog.current;
    if (!open || !element) return;
    element.showModal();
    closeButton.current?.focus();
    return () => {
      element.close();
      trigger.current?.focus();
    };
  }, [open]);
  return (
    <Loaded query={query}>
      {(gallery) => {
        const shots = gallery.screenshots ?? [];
        const shot = selected === null ? undefined : shots[selected];
        const large = shots[preview] ?? shots[0];
        const step = (by: number) =>
          setSelected((current) => (current === null ? current : (current + by + shots.length) % shots.length));
        const show = (index: number) => (event: { currentTarget: HTMLButtonElement }) => {
          trigger.current = event.currentTarget;
          setSelected(index);
        };
        return (
          <div data-plugin-gallery-content className="min-w-0 space-y-3">
            {large && (
              <Button
                variant="ghost"
                data-plugin-gallery-preview
                className="block h-auto w-full p-0"
                aria-label={t("plugins.fullSizeFor", { caption: large.caption })}
                onClick={show(shots.indexOf(large))}
              >
                <img
                  src={large.url}
                  alt={large.caption}
                  referrerPolicy="no-referrer"
                  className="max-h-72 w-full rounded-md object-contain"
                />
              </Button>
            )}
            {shots.length > 0 ? (
              <ul aria-label={t("plugins.chooseScreenshot")} className="flex min-w-0 flex-wrap gap-2">
                {shots.map((image, index) => (
                  <li key={`${image.url}-${image.caption}-${image.surface}`}>
                    <Button
                      variant="outline"
                      className="h-auto min-h-11 w-28 flex-col items-start gap-1 p-1"
                      aria-label={t("plugins.fullSizeFor", { caption: image.caption })}
                      aria-current={index === preview ? "true" : undefined}
                      onMouseEnter={() => setPreview(index)}
                      onFocus={() => setPreview(index)}
                      onClick={show(index)}
                    >
                      <img
                        src={image.url}
                        alt=""
                        loading="lazy"
                        referrerPolicy="no-referrer"
                        className="h-14 w-full rounded-sm object-contain"
                      />
                      <span className="line-clamp-2 w-full whitespace-normal break-words text-left text-xs">
                        {image.caption}
                      </span>
                    </Button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted-foreground">{t("plugins.noScreenshots")}</p>
            )}
            {shot && (
              <dialog
                ref={dialog}
                aria-label={shot.caption}
                aria-modal="true"
                className="fixed inset-0 m-0 h-dvh max-h-none w-full max-w-none flex-col gap-3 bg-background p-4 text-foreground open:flex"
                onKeyDown={(event) => {
                  if (event.key === "Escape") event.stopPropagation();
                  if (shots.length < 2) return;
                  if (event.key === "ArrowLeft") step(-1);
                  if (event.key === "ArrowRight") step(1);
                }}
                onTouchStart={(event) => {
                  swipeStart.current = event.touches[0]?.clientX ?? null;
                }}
                onTouchEnd={(event) => {
                  const start = swipeStart.current;
                  const end = event.changedTouches[0]?.clientX;
                  swipeStart.current = null;
                  if (start === null || end === undefined || shots.length < 2) return;
                  if (Math.abs(end - start) >= SWIPE_PX) step(end < start ? 1 : -1);
                }}
                onCancel={(event) => {
                  event.preventDefault();
                  setSelected(null);
                }}
              >
                <Button
                  ref={closeButton}
                  variant="outline"
                  className="self-end"
                  aria-label={t("plugins.closeScreenshot")}
                  title={t("plugins.closeScreenshot")}
                  onClick={() => setSelected(null)}
                >
                  <X aria-hidden />
                </Button>
                <img
                  src={shot.url}
                  alt={shot.caption}
                  referrerPolicy="no-referrer"
                  className="min-h-0 w-full flex-1 object-contain"
                />
                <p className="break-words text-center text-sm">{shot.caption}</p>
                {shots.length > 1 && <hr className="border-border" />}
                {shots.length > 1 && (
                  <div className="flex justify-center gap-3">
                    <Button
                      variant="outline"
                      aria-label={t("plugins.previousScreenshot")}
                      title={t("plugins.previousScreenshot")}
                      onClick={() => step(-1)}
                    >
                      <ChevronLeft aria-hidden />
                    </Button>
                    <Button
                      variant="outline"
                      aria-label={t("plugins.nextScreenshot")}
                      title={t("plugins.nextScreenshot")}
                      onClick={() => step(1)}
                    >
                      <ChevronRight aria-hidden />
                    </Button>
                  </div>
                )}
              </dialog>
            )}
            {gallery.notice && <p className="text-sm text-muted-foreground">{gallery.notice}</p>}
            {(gallery.soundscapes?.length ?? 0) > 0 && (
              <div>
                <h4 className="text-sm font-medium">{t("plugins.soundscapes")}</h4>
                <p className="text-xs text-muted-foreground">{t("plugins.youtubeOnClick")}</p>
                <ul className="space-y-1">
                  {gallery.soundscapes?.map((sound) => (
                    <li key={sound.url}>
                      <PublicMediaLink
                        href={sound.url}
                        className="inline-flex min-h-11 items-center gap-2 break-words text-sm underline underline-offset-4"
                      >
                        {sound.title} · {t("plugins.watchSoundscape")}
                        <ExternalLink aria-hidden className="size-3 shrink-0" />
                      </PublicMediaLink>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        );
      }}
    </Loaded>
  );
}
