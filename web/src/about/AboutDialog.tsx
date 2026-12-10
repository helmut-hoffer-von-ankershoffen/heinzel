// About Heinzelmännchen: what is installed, in one dialog, opened from the footer version or the desktop app menu.
import { useQuery } from "@tanstack/react-query";
import { Copy, ExternalLink, FileText, X } from "lucide-react";
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useInfo, useWorkspaceVersion } from "@/api/queries";
import { HeinzelSwarm } from "@/components/HeinzelSwarm";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { shownSource } from "@/lib/shownSource";
import { loadedFrontend, surfaceDetails } from "@/lib/surfaceDiagnostics";
import { installedTime } from "@/lib/zoneTime";
import { type Machine, machineRows } from "./machine";
import { onMenuAction } from "./menu";
import { RecentClients } from "./RecentClients";

const REPOSITORY = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel";
const loadedAsset = loadedFrontend(document);

type Desktop = { version: string; path: string; operatingSystem?: string };
type Bridge = {
  about?: () => Promise<Desktop>;
  clientFlavor?: "native" | "electron";
  clientOS?: string;
  workspaceAudio?: boolean;
  remoteWorkspace?: boolean;
};

const desktopBridge = (): Bridge | undefined => (window as Window & { heinzelDesktop?: Bridge }).heinzelDesktop;

type Info = NonNullable<ReturnType<typeof useInfo>["data"]>;
export type Client = "native" | "electron" | "browser";

/** The older Native bridge advertised no workspace audio, even when it offered local About details. */
export const clientHere = (bridge: Bridge | undefined = desktopBridge()): Client => {
  if (!bridge) return "browser";
  if (bridge.clientFlavor) return bridge.clientFlavor;
  if (bridge.remoteWorkspace === true) return "electron";
  return bridge.workspaceAudio === false || !bridge.about ? "native" : "electron";
};

const clientLabel = (client: Client) =>
  t(client === "native" ? "about.nativeApp" : client === "electron" ? "about.electronApp" : "about.browser");

function currentApplication(desktop: Desktop | null) {
  const bridge = desktopBridge();
  const client = clientHere(bridge);
  if (client === "browser") return null;
  return {
    type: client === "native" ? "Native" : "Electron",
    version: desktop?.version,
    path: desktop?.path,
    os: desktop?.operatingSystem ?? bridge?.clientOS,
  };
}

/** The desktop app's row: its variant and version (`Native app 0.9.53`) and path, from the API, else the bridge. */
export function desktopApp(info: Info, desktop: Desktop | null): { name: string; path: string } | null {
  const app = info.desktop_app;
  if (app) {
    const variant = app.variant ? clientLabel(app.variant) : t("about.desktop");
    return { name: app.version ? `${variant} ${app.version}` : variant, path: app.path };
  }
  if (!desktop) return null;
  const variant = clientHere() === "native" ? "native" : "electron";
  return { name: `${clientLabel(variant)} ${desktop.version}`, path: desktop.path };
}

const isFirstParty = (repository: string | null) =>
  repository?.startsWith("https://github.com/helmut-hoffer-von-ankershoffen/") === true;

/** What a plugin was installed from; its metadata's repository only for an install from an index. */
const sourceOf = (plugin: { installed_from?: string | null; repository: string | null }) =>
  plugin.installed_from ?? plugin.repository;

/** ` <source>` for the copied details; nothing when no source is known. */
const sourceDetail = (plugin: Parameters<typeof sourceOf>[0]) => {
  const source = sourceOf(plugin);
  return source ? ` ${shownSource(source)}` : "";
};

/** The installed plugins, one row per distribution, as the API lists them. */
export const pluginsOf = (info: Info) => info.plugins ?? [];

/** The same lines as `hz --version`, plus the daemon and the desktop app. */
export function detailsText(
  info: Info,
  desktop: Desktop | null,
  frontend: string | null = null,
  surfaces: string[] = [],
  machine: Machine | null = null,
): string {
  const lines = [`hz ${info.version}`];
  if (info.repository) lines.push(`repository ${info.repository}`);
  lines.push(
    `python ${info.python_version} (${info.python_executable})`,
    `platform ${info.platform}`,
    `installation ${info.installation}${info.installed ? ` (installed ${info.installed})` : ""}`,
    `background service running ${info.version}`,
  );
  if (machine) for (const [label, value] of machineRows(machine)) lines.push(`${label.toLowerCase()} ${value}`);
  const app = desktopApp(info, desktop);
  if (app) lines.push(`desktop ${app.name} ${app.path}`);
  lines.push(`client ${clientLabel(clientHere())}`);
  const application = currentApplication(desktop);
  if (application) {
    lines.push(`application type ${application.type}`);
    if (application.version) lines.push(`application version ${application.version}`);
    if (application.path) lines.push(`application location ${application.path}`);
    if (application.os) lines.push(`application operating system ${application.os}`);
  }
  if (frontend) lines.push(`loaded frontend entrypoint ${frontend}`);
  else if (desktop) lines.push("loaded frontend entrypoint unavailable");
  lines.push(...surfaces);
  for (const plugin of pluginsOf(info))
    lines.push(
      `plugin ${plugin.name} ${plugin.version} ${plugin.source}${plugin.installed ? ` installed ${plugin.installed}` : ""}${sourceDetail(plugin)}`,
    );
  return lines.join("\n");
}

function useDesktop(enabled: boolean) {
  return useQuery({
    queryKey: ["desktop", "about"],
    queryFn: () => desktopBridge()?.about?.() ?? Promise.resolve(null),
    enabled: enabled && Boolean(desktopBridge()?.about),
    staleTime: Infinity,
    retry: false,
  });
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-3 py-0.5">
      <dt className="w-24 shrink-0 text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

/** Mounted once; opens on the `about` menu action and copies the details on `copy`. */
export function AboutDialog() {
  const [open, setOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  const info = useInfo();
  const version = useWorkspaceVersion(open);
  const answeringVersion = version.data?.web?.version ?? info.data?.version;
  const installedCore = version.data?.installed?.version?.trim();
  const machine = version.data?.machine ?? null;
  const desktop = useDesktop(true);
  const [copied, setCopied] = useState(false);
  const titleId = useId();
  const installed = info.data ? desktopApp(info.data, null) : null;
  const application = currentApplication(desktop.data ?? null);
  const currentDetails = useCallback(
    () => (info.data ? detailsText(info.data, desktop.data ?? null, loadedAsset, surfaceDetails(), machine) : null),
    [info.data, desktop.data, machine],
  );
  const details = currentDetails();
  useEffect(
    () =>
      onMenuAction(["about", "copy"], (action, event) => {
        if (action === "about") {
          event.preventDefault();
          if (!dialog.current) {
            returnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
            setOpen(true);
          }
        } else {
          const current = currentDetails();
          if (current) void navigator.clipboard.writeText(current);
        }
      }),
    [currentDetails],
  );
  useLayoutEffect(() => {
    const element = dialog.current;
    if (!open || !element) return;
    element.showModal();
    closeButton.current?.focus();
    return () => {
      element.close();
      if (returnFocus.current?.isConnected) returnFocus.current.focus();
    };
  }, [open]);
  if (!open) return null;
  const close = () => setOpen(false);
  const copy = async () => {
    const current = currentDetails();
    if (!current) return;
    await navigator.clipboard.writeText(current);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };
  const data = info.data;
  return createPortal(
    <dialog
      ref={dialog}
      data-hz-about-dialog=""
      aria-modal="true"
      aria-labelledby={titleId}
      className="viewport-overlay fixed z-(--layer-modal) m-0 flex max-h-none max-w-none items-center justify-center border-0 bg-transparent p-4 text-foreground backdrop:bg-black/50"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) close();
      }}
      onCancel={(event) => {
        event.preventDefault();
        close();
      }}
      onClose={close}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          close();
        }
        if (event.key !== "Tab") return;
        const controls = event.currentTarget.querySelectorAll<HTMLElement>("button:not(:disabled), a[href]");
        const first = controls[0];
        const last = controls[controls.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last?.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first?.focus();
        }
      }}
    >
      {/* The native modal makes the background inert; this panel stops backdrop clicks. */}
      <div className="flex max-h-full w-[min(32rem,100%)] flex-col overflow-hidden rounded-xl border border-border bg-popover text-sm shadow-2xl">
        <div className="min-h-0 flex-1 overflow-y-auto p-5">
          <header className="flex items-center gap-3">
            <span role="img" aria-label={t("app.name")} className="size-12 shrink-0 overflow-hidden">
              <HeinzelSwarm className="size-12" />
            </span>
            <div>
              <h2 id={titleId} className="text-lg font-medium">
                {t("app.name")}
              </h2>
              <p className="text-xs text-muted-foreground">{t("status.tagline")}</p>
            </div>
          </header>
          {(application || installed) && (
            <>
              <h3 className="mt-4 mb-1 font-medium">{t("about.application")}</h3>
              <dl data-hz-about-section="application">
                {application ? (
                  <>
                    <Row label={t("about.type")}>{application.type}</Row>
                    {application.version && <Row label={t("about.version")}>{application.version}</Row>}
                    {application.path && <Row label={t("about.location")}>{application.path}</Row>}
                    {application.os && <Row label={t("about.operatingSystem")}>{application.os}</Row>}
                  </>
                ) : (
                  <Row label={t("about.client")}>{t("about.browser")}</Row>
                )}
                {/* The desktop app installed with this workspace is an application, not part of the hz side. */}
                {installed && (
                  <Row label={t("about.desktop")}>
                    {installed.name}
                    <span className="block text-xs text-muted-foreground">{installed.path}</span>
                  </Row>
                )}
              </dl>
            </>
          )}
          {data && <h3 className="mt-4 mb-1 font-medium">{t("about.workspace")}</h3>}
          {data ? (
            <>
              <dl data-hz-about-section="workspace">
                <Row label={t("about.version")}>
                  hz {answeringVersion}
                  {data.installed && (
                    <span className="block text-xs text-muted-foreground">
                      {t("about.installedOn", { date: installedTime(data.installed) })}
                    </span>
                  )}
                </Row>
                {installedCore && installedCore.toLowerCase() !== "unknown" && installedCore !== answeringVersion && (
                  <Row label={t("about.installedVersion")}>{installedCore}</Row>
                )}
                {!application && !installed && <Row label={t("about.client")}>{t("about.browser")}</Row>}
                <Row label={t("about.daemon")}>{t("about.daemonRunning", { version: data.version })}</Row>
                <Row label={t("about.python")}>{data.python_version}</Row>
                {/* An older server reports no machine facts; its platform string stays then. */}
                {!machine && <Row label={t("about.platform")}>{data.platform}</Row>}
                <Row label={t("about.installation")}>{data.installation}</Row>
                {machine &&
                  machineRows(machine).map(([label, value]) => (
                    <Row key={label} label={label}>
                      {value}
                    </Row>
                  ))}
                {data.latest_release && data.latest_release !== data.version && (
                  <Row label={t("about.latest")}>{data.latest_release}</Row>
                )}
              </dl>
              <h3 className="mt-4 mb-1 font-medium">{t("about.plugins")}</h3>
              {pluginsOf(data).length === 0 ? (
                <p className="text-muted-foreground">{t("about.noPlugins")}</p>
              ) : (
                <table className="w-full text-left text-xs">
                  <thead className="text-muted-foreground">
                    <tr>
                      <th className="py-1 pr-2 font-normal">{t("about.pluginName")}</th>
                      <th className="py-1 pr-2 font-normal">{t("about.pluginVersion")}</th>
                      <th className="py-1 pr-2 font-normal">{t("about.pluginSource")}</th>
                      <th className="py-1 font-normal">{t("about.pluginInstalled")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pluginsOf(data).map((plugin) => (
                      <tr key={plugin.name} className="border-b border-border">
                        <td className="py-1 pr-2 break-all">{plugin.name}</td>
                        <td className="py-1 pr-2">{plugin.version}</td>
                        <td className="py-1 pr-2">
                          {/* The source on the left, its tag at the column's right edge: the tags line up. */}
                          <div className="flex items-center justify-between gap-1">
                            <span className="whitespace-nowrap">{plugin.source}</span>
                            {isFirstParty(sourceOf(plugin)) && (
                              <span
                                data-first-party=""
                                className="shrink-0 rounded-full bg-muted px-1.5 py-0.5 text-[10px] whitespace-nowrap"
                              >
                                {t("about.firstParty")}
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="py-1">{plugin.installed ? installedTime(plugin.installed) : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </>
          ) : (
            <p className="mt-4 text-muted-foreground">{info.isError ? t("about.unavailable") : t("about.loading")}</p>
          )}
          {open && <RecentClients />}
        </div>
        <footer className="shrink-0 px-4 pb-3">
          <PaneActions>
            <PaneAction key="copy" icon={Copy} disabled={!details} onClick={() => void copy()}>
              {copied ? t("about.copied") : t("about.copy")}
            </PaneAction>
            {data && (
              <PaneAction key="release" icon={FileText} href={`${REPOSITORY}/releases/tag/v${data.version}`}>
                {t("status.release")}
              </PaneAction>
            )}
            <PaneAction key="repository" icon={ExternalLink} href={REPOSITORY}>
              {t("about.repository")}
            </PaneAction>
            <PaneAction key="close" ref={closeButton} icon={X} className="ml-auto" onClick={close} autoFocus>
              {t("op.close")}
            </PaneAction>
          </PaneActions>
        </footer>
      </div>
    </dialog>,
    document.body,
  );
}
