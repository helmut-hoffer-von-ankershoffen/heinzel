import { fetchWorkspace, type SchemaUpdatePlan, type SchemaUpdateResult } from "@/api/client";
import { stream } from "@/api/stream";
import { token } from "@/api/token";
import {
  type ApplyOptions,
  clearOwnedShellCaches,
  type Lifecycle,
  type LifecycleTransport,
  lifecycleTransport,
  RestartApplyError,
  restartAndApply,
} from "@/features/runtime/lifecycle/controller";
import { mergePhase, type Phase, type PhaseState, parsePhase } from "@/lib/operationRun";
import { compareCodeUnits } from "@/lib/sort";
import { preserveUpdateWork } from "./work";

export type UpdateStatus = {
  current: string;
  latest: string | null;
  installed_at: string | null;
  available: boolean;
  supported: boolean;
  /** When the release source was last asked, answered or not. Older servers do not send the three check facts. */
  checked_at?: string | null;
  /** When the release source last answered. */
  last_ok_at?: string | null;
  check_failed?: boolean;
  /** Why the release source did not answer, in one line; older servers omit it. */
  check_error?: string | null;
  reason: string | null;
  /** The core the installation holds when it differs from the one this server loaded; older servers omit it. */
  installed?: string | null;
  /** Whether no chat answer, install or daemon job runs on the server now; older servers omit it. */
  idle?: boolean;
  /** As `idle`, but a daemon job doesn't count: the desktop app's own restart waits for this; older servers omit it. */
  app_idle?: boolean;
  /** The desktop app on this Mac and whether it is older than this server; none without one or on older servers. */
  desktop?: DesktopAppStatus | null;
};
export type DesktopAppStatus = {
  version: string | null;
  variant: "native" | "electron" | null;
  behind: boolean;
  /** Its update to this release failed and the next automatic one is not due, or never comes; older servers omit it. */
  held?: boolean;
  /** How many attempts to bring it to this release failed. */
  failures?: number;
  /** Why its update waits now, and when hz tries again by itself; older servers omit both. */
  waits_for?: string | null;
  next_try_at?: string | null;
};
export type Frontend = { version: string; identity: string; entrypoints: string[]; files: Record<string, string> };
type Receipt = {
  stage: "uncertain" | "installed" | "reloading";
  /** Loading an already installed core: nothing was installed, so an unverifiable attempt can be dropped. */
  load?: boolean;
  result?: SchemaUpdateResult;
  running?: Lifecycle;
  frontend?: Frontend;
};
const KEY = "hz.update.receipt";
const HASH = /^[a-f0-9]{64}$/;
const ASSET = /^\/assets\/[A-Za-z0-9_.-]+$/;

/** What the person agreed to in the confirmation: the plan as shown, and whether the desktop app comes along. */
export type UpdateAnswers = {
  /** The token of the plan the person saw; the server installs exactly that plan or changes nothing. */
  plan: string;
  desktop?: boolean;
};

export interface UpdateTransport {
  lifecycle: LifecycleTransport;
  /** Install hz and its plugins as the person agreed, telling each step the server reports as it happens. */
  install(signal: AbortSignal, onPhase?: (phase: Phase) => void, answers?: UpdateAnswers): Promise<SchemaUpdateResult>;
  frontend(signal: AbortSignal): Promise<Frontend>;
  assets(build: Frontend, signal: AbortSignal, loaded: boolean): Promise<void>;
  clean(): Promise<void>;
  reload(): void;
}

async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetchWorkspace(
    new Request(new URL(`/api${path}`, window.location.origin), {
      cache: "no-store",
      signal,
      headers: { Authorization: `Bearer ${token() ?? ""}` },
    }),
  );
  if (!response.ok) throw new Error(`Update verification was refused (${response.status}).`);
  return response.json() as Promise<T>;
}

/** A read whose answer was lost never settles: hz restarted under it, or the page slept while it came. */
const STATUS_MS = 8_000;

/**
 * The update facts. `app` tells hz, for its log, what of the Mac app is in use (`appWord`).
 *
 * A read without an end stopped every later one behind it: the Mac app stayed on its old version for good (bc8p1). So
 * one that takes `STATUS_MS` is given up and read once more at once, for a hidden page is awake for seconds only.
 */
export async function readUpdateStatus(signal: AbortSignal, app: string | null = null): Promise<UpdateStatus> {
  const path = app === null ? "/update-status" : `/update-status?app=${app}`;
  for (let last = false; ; last = true) {
    const ended = new AbortController();
    const began = Date.now();
    // By the clock, looked at every second: a page that sleeps stops its timers, not the time.
    const late = window.setInterval(() => Date.now() - began >= STATUS_MS && ended.abort(), 1_000);
    try {
      return await read<UpdateStatus>(path, AbortSignal.any([signal, ended.signal]));
    } catch (error) {
      if (last || signal.aborted || !ended.signal.aborted) throw error;
    } finally {
      window.clearInterval(late);
    }
  }
}

/**
 * Update the desktop app to this server's release: the server runs `hz app install --restart` on its own, which
 * quits the app, replaces it and opens it again. Its answer comes before the app quits. An app nobody sees when it
 * restarts by itself opens again behind whatever is in front.
 */
export async function updateDesktopApp(signal: AbortSignal, automatic = false): Promise<void> {
  const unseen = document.visibilityState === "hidden" ? "&background=true" : "";
  const how = automatic ? `?automatic=true${unseen}` : "";
  const response = await fetch(
    new Request(new URL(`/api/update-status/desktop${how}`, window.location.origin), {
      method: "POST",
      cache: "no-store",
      signal,
      headers: { Authorization: `Bearer ${token() ?? ""}` },
    }),
  );
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(
      typeof body?.detail === "string" ? body.detail : `The desktop app update was refused (${response.status}).`,
    );
  }
}

/** The server installed nothing because the plan changed; `plan` is the new one, to show before another click. */
export class PlanChanged extends Error {
  constructor(
    message: string,
    readonly plan: SchemaUpdatePlan | null,
  ) {
    super(message);
    this.name = "PlanChanged";
  }
}

/** What an update would change (hz, each plugin, the desktop app); it only asks, nothing is installed. */
export async function readUpdatePlan(signal: AbortSignal): Promise<SchemaUpdatePlan> {
  const result = await stream<SchemaUpdateResult>("/system/update", { preview: true }, () => {}, signal);
  const plan = result?.previewed === true ? result.plan : null;
  // Without a plan that can be named there is nothing a person could agree to.
  if (!plan?.token) throw new Error("The server sent no update plan.");
  return plan;
}

function validFrontend(value: Frontend): Frontend {
  if (
    !value ||
    !HASH.test(value.identity) ||
    typeof value.version !== "string" ||
    !value.entrypoints?.length ||
    !value.files ||
    Object.keys(value.files).length > 128 ||
    value.entrypoints.some((path) => !ASSET.test(path) || !value.files[path]) ||
    Object.entries(value.files).some(([path, hash]) => !ASSET.test(path) || !HASH.test(hash))
  )
    throw new Error("The installed frontend descriptor is invalid.");
  return value;
}

export function loadedEntrypoints(document_: Document = document): string[] {
  return [...document_.querySelectorAll<HTMLScriptElement | HTMLLinkElement>('script[src],link[rel="stylesheet"]')]
    .map(
      (element) =>
        new URL(element.getAttribute(element.tagName === "SCRIPT" ? "src" : "href") ?? "", window.location.origin),
    )
    .map((url) => (url.origin === window.location.origin ? url.pathname : ""))
    .sort(compareCodeUnits);
}

async function verifyAssets(build: Frontend, signal: AbortSignal, loaded: boolean): Promise<void> {
  validFrontend(build);
  if (loaded && JSON.stringify(loadedEntrypoints()) !== JSON.stringify([...build.entrypoints].sort(compareCodeUnits)))
    throw new Error("The page still has different frontend assets. Reload again to finish updating.");
  const html = await fetch(new Request(new URL("/", window.location.origin), { signal, cache: "no-store" }));
  if (
    !html.ok ||
    JSON.stringify(loadedEntrypoints(new DOMParser().parseFromString(await html.text(), "text/html"))) !==
      JSON.stringify([...build.entrypoints].sort(compareCodeUnits))
  )
    throw new Error("The current HTML does not match the verified frontend build.");
  for (const [path, expected] of Object.entries(build.files)) {
    const response = await fetch(new Request(new URL(path, window.location.origin), { signal, cache: "reload" }));
    if (!response.ok) throw new Error("An installed frontend asset is unavailable.");
    const bytes = await response.arrayBuffer();
    if (bytes.byteLength > 8 * 1024 * 1024) throw new Error("An installed frontend asset exceeded its limit.");
    const hash = [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))]
      .map((byte) => byte.toString(16).padStart(2, "0"))
      .join("");
    if (hash !== expected) throw new Error("An installed frontend asset did not match its verified bytes.");
  }
}

export const updateTransport: UpdateTransport = {
  lifecycle: lifecycleTransport,
  install: (signal, onPhase, answers) =>
    stream<SchemaUpdateResult>(
      "/system/update",
      // The person confirmed this very plan in the dialog: its pinned plugins move, and the desktop app as they chose.
      answers ? { yes: true, plan: answers.plan, desktop: answers.desktop === true } : {},
      ({ event, data }) => {
        const phase = event === "phase" ? parsePhase(data) : null;
        if (phase) onPhase?.(phase);
      },
      signal,
    ),
  frontend: async (signal) => validFrontend(await read<Frontend>("/frontend", signal)),
  assets: verifyAssets,
  clean: async () => {
    if (window.caches) await clearOwnedShellCaches();
    const worker = await navigator.serviceWorker?.getRegistration("/");
    // Another application's root-scope worker is never updated or unregistered by hz.
    if (worker?.active && worker.active.scriptURL === new URL("/sw.js", window.location.origin).href)
      await worker.update();
  },
  reload: () => window.location.reload(),
};

function save(receipt: Receipt): void {
  const encoded = JSON.stringify(receipt);
  sessionStorage.setItem(KEY, encoded);
  if (sessionStorage.getItem(KEY) !== encoded) throw new Error("Update recovery could not be saved in this tab.");
}

export function pendingUpdate(): Receipt | null {
  const text = sessionStorage.getItem(KEY);
  if (text && dropUnverifiableLoad(text)) return null;
  if (!text) return null;
  try {
    const value = JSON.parse(text) as Receipt;
    if (!["uncertain", "installed", "reloading"].includes(value.stage)) throw new Error();
    return value;
  } catch {
    throw new Error("Saved update recovery data is invalid; inspect the installation before another update.");
  }
}

/**
 * A load attempt that did not reach a verified replacement (refused, wrong version, timed out, or the tab reloaded
 * while it was being observed) installed nothing, so it leaves no recovery to inspect: drop it and offer loading again.
 */
function dropUnverifiableLoad(text: string): boolean {
  try {
    const receipt = JSON.parse(text) as Receipt;
    if (receipt.load !== true || canVerifyUpdate(receipt)) return false;
  } catch {
    return false;
  }
  sessionStorage.removeItem(KEY);
  return true;
}

async function bounded<T>(run: (signal: AbortSignal) => Promise<T>, owner: AbortSignal, timeout: number): Promise<T> {
  owner.throwIfAborted();
  const controller = new AbortController();
  const signal = AbortSignal.any([owner, controller.signal]);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stop = () => {};
  try {
    return await Promise.race([
      run(signal),
      new Promise<never>((_resolve, reject) => {
        stop = () => reject(signal.reason);
        signal.addEventListener("abort", stop, { once: true });
        timer = setTimeout(
          () => controller.abort(new Error("The update step did not finish; inspect its outcome before retrying.")),
          timeout,
        );
      }),
    ]);
  } finally {
    clearTimeout(timer);
    signal.removeEventListener("abort", stop);
    controller.abort();
  }
}

/**
 * The update's steps as one list: the server's (asking, installing, each plugin, the background services) as it
 * reports them, then the app's own (restart, files, reload), each told when it starts and ends.
 */
class UpdateSteps {
  private server: Phase[] = [];
  private local: Phase[] = [
    { id: "restart", label: "Restarting hz and checking its version", state: "pending" },
    { id: "frontend", label: "Checking the app's files", state: "pending" },
    { id: "reload", label: "Reloading the app", state: "pending" },
  ];
  private running: string | null = null;
  constructor(private readonly report: (phases: Phase[]) => void) {}
  private tell() {
    this.report([...this.server, ...this.local]);
  }
  /** A step the server reported; a later report of the same step replaces it. */
  readonly heard = (phase: Phase) => {
    this.server = mergePhase(this.server, phase);
    this.tell();
  };
  mark(id: string, state: PhaseState) {
    this.local = this.local.map((entry) => (entry.id === id ? { ...entry, state } : entry));
    this.running = state === "running" ? id : this.running === id ? null : this.running;
    this.tell();
  }
  /** The app's step that was running failed with the error that stopped the update. */
  failed(error: unknown) {
    if (!this.running) return;
    const detail = error instanceof Error ? error.message : String(error);
    this.local = this.local.map((entry) => (entry.id === this.running ? { ...entry, state: "failed", detail } : entry));
    this.running = null;
    this.tell();
  }
}

/** Only the explicit update gesture calls this; any uncertain attempt remains recorded and is never replayed. */
export async function startUpdate(
  signal: AbortSignal,
  onPhase: (phase: string) => void,
  transport = updateTransport,
  onSteps: (phases: Phase[]) => void = () => {},
  answers?: UpdateAnswers,
): Promise<string> {
  if (pendingUpdate()) throw new Error("An update needs verification; installation will not be repeated.");
  const before = await bounded((signal) => transport.lifecycle.read(signal), signal, 4_000);
  if (!before.restartable) throw new Error("This server cannot restart; update it where it was installed.");
  preserveUpdateWork();
  save({ stage: "uncertain" });
  onPhase("Updating core and plugins…");
  const steps = new UpdateSteps(onSteps);
  // The desktop app's own download can take as long again as the install it follows.
  const limit = answers?.desktop ? 1_800_000 : 900_000;
  const result = await bounded((signal) => transport.install(signal, steps.heard, answers), signal, limit);
  if (!result || typeof result.after !== "string" || !result.after.trim() || !Array.isArray(result.plugins))
    throw new Error("The updater returned no verifiable result; inspect the installation.");
  if (result.previewed) {
    // A release appeared after the plan was shown: nothing was installed, and the person must see the new plan.
    sessionStorage.removeItem(KEY);
    throw new PlanChanged(result.message, result.plan?.token ? result.plan : null);
  }
  if (!result.updated) {
    sessionStorage.removeItem(KEY);
    return result.message;
  }
  save({ stage: "installed", result });
  try {
    preserveUpdateWork();
    onPhase("Restarting and verifying hz…");
    steps.mark("restart", "running");
    const running = await restartAndApply(
      { confirmed: true, version: result.after },
      { signal, transport: transport.lifecycle },
    );
    steps.mark("restart", "done");
    save({ stage: "installed", result, running });
    return await reloadVerifiedUpdate(result, running, signal, transport, onPhase, steps);
  } catch (error) {
    steps.failed(error);
    throw error;
  }
}

/**
 * Load a core that is already installed but not running (a missed restart after an update elsewhere): restart this
 * server once, require a new instance with exactly that version and the startup settings, then verify the files and
 * reload through the same receipt as an update. Nothing is installed, so a failure changes nothing on disk.
 */
export async function loadInstalledCore(
  installed: string,
  signal: AbortSignal,
  onPhase: (phase: string) => void = () => {},
  transport = updateTransport,
  onSteps: (phases: Phase[]) => void = () => {},
  /** Restart timing; the defaults are the lifecycle controller's. */
  timing: Pick<ApplyOptions, "timeout" | "interval" | "staleAfter" | "requestTimeout" | "readinessTimeout"> = {},
): Promise<string> {
  if (pendingUpdate()) throw new Error("An update needs verification; installation will not be repeated.");
  if (!installed.trim()) throw new Error("The installed version is unknown; inspect the installation.");
  const before = await bounded((signal) => transport.lifecycle.read(signal), signal, 4_000);
  if (!before.restartable) throw new Error("This server cannot restart itself; quit Heinzel and open it again.");
  if (before.version === installed) return `Heinzelmännchen ${installed} is running.`;
  preserveUpdateWork();
  const result: SchemaUpdateResult = {
    updated: true,
    before: before.version,
    after: installed,
    latest: null,
    pinned_to: null,
    previewed: false,
    next: [],
    plugins: [],
    message: `Heinzelmännchen ${installed} is running.`,
  };
  const steps = new UpdateSteps(onSteps);
  try {
    onPhase("Restarting and verifying hz…");
    steps.mark("restart", "running");
    // Record the attempt only right before the restart is sent: a refusal before that changed nothing, and leaves
    // nothing to verify. After it, the outcome is observed, never replayed.
    const running = await restartAndApply(
      { confirmed: true, version: installed },
      {
        ...timing,
        signal,
        transport: transport.lifecycle,
        onObservation: () => save({ stage: "installed", load: true, result }),
      },
    );
    steps.mark("restart", "done");
    save({ stage: "installed", load: true, result, running });
    return await reloadVerifiedUpdate(result, running, signal, transport, onPhase, steps, true);
  } catch (error) {
    // Stale (never restarted), refused, wrong version or timed out: nothing was installed and no verified
    // replacement exists, so leave no receipt to inspect; loading again stays available.
    if (error instanceof RestartApplyError) sessionStorage.removeItem(KEY);
    steps.failed(error);
    throw error;
  }
}

async function reloadVerifiedUpdate(
  result: SchemaUpdateResult,
  running: Lifecycle,
  signal: AbortSignal,
  transport: UpdateTransport,
  onPhase: (phase: string) => void = () => {},
  steps?: UpdateSteps,
  load?: boolean,
): Promise<string> {
  steps?.mark("frontend", "running");
  const frontend = await bounded((signal) => transport.frontend(signal), signal, 4_000);
  if (frontend.version !== running.version) throw new Error("The frontend belongs to a different workspace version.");
  onPhase("Checking frontend assets…");
  await bounded((signal) => transport.assets(frontend, signal, false), signal, 30_000);
  await bounded(() => transport.clean(), signal, 15_000);
  steps?.mark("frontend", "done");
  preserveUpdateWork();
  save({ stage: "reloading", ...(load ? { load } : {}), result, running, frontend });
  steps?.mark("reload", "running");
  transport.reload();
  return "Reloading to verify the updated app…";
}

export function canVerifyUpdate(receipt: Receipt): receipt is Receipt & Required<Pick<Receipt, "result" | "running">> {
  const { stage, result, running, frontend } = receipt;
  if (
    result?.updated !== true ||
    typeof result.after !== "string" ||
    !result.after.trim() ||
    typeof result.message !== "string" ||
    typeof running?.instance !== "string" ||
    !running.instance.trim() ||
    running.version !== result.after
  )
    return false;
  if (stage === "installed") return true;
  if (stage !== "reloading" || !frontend || frontend.version !== running.version) return false;
  try {
    validFrontend(frontend);
    return true;
  } catch {
    return false;
  }
}

/** Observe the recorded replacement and frontend without repeating installation or restart. */
export async function finishUpdate(signal: AbortSignal, transport = updateTransport): Promise<string | null> {
  const receipt = pendingUpdate();
  if (!receipt) return null;
  if (!canVerifyUpdate(receipt))
    throw new Error("Update verification needs more evidence. Run hz system info to inspect the installation.");
  const { result, running: expected } = receipt;
  const running = await bounded((signal) => transport.lifecycle.read(signal), signal, 4_000);
  if (running.instance !== expected.instance || running.version !== result.after)
    throw new Error("The reloaded app is not connected to the verified replacement version.");
  if (receipt.stage === "installed")
    return reloadVerifiedUpdate(result, running, signal, transport, undefined, undefined, receipt.load);
  const frontend = await bounded((signal) => transport.frontend(signal), signal, 4_000);
  if (frontend.version !== running.version || frontend.identity !== receipt.frontend?.identity)
    throw new Error("The frontend build changed before reload verification completed.");
  await bounded((signal) => transport.assets(frontend, signal, true), signal, 30_000);
  sessionStorage.removeItem(KEY);
  return receipt.result.message;
}
