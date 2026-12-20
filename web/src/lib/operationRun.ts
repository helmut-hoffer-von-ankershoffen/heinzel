// One write the app runs on the person's confirmation and shows while it happens (ADR 0056): the confirmation, the
// real steps the operation reports (`phase` events of `POST /api/stream/<path>`, ADR 0045), and how it ended. The
// state lives here, not in a component, so a footer that re-lays itself out cannot lose a running install.
import { type ReactNode, useEffect, useId, useSyncExternalStore } from "react";
import type { SchemaOperationCall } from "@/api/client";
import { stream } from "@/api/stream";
import { daemonRestartResult } from "@/lib/daemonRestart";

export type PhaseState = "pending" | "running" | "done" | "warn" | "skipped" | "failed";
export type Phase = { id: string; label: string; state: PhaseState; detail?: string };
/**
 * A write the app drives itself (an install that restarts hz and reloads the page) instead of one streamed call: the
 * dialog asks with `consent`, `details` and `action`, then runs `run`, which reports every step it takes.
 */
export type DrivenOperation = {
  /** Stable identity for reconnecting a restored write to its existing dialog across component remounts. */
  identity?: string;
  /** What it does and what follows from it, one short line each, shown above the buttons. */
  consent: string[];
  /** The title while it runs and once it is done, e.g. Installing heinzel-x and Installed heinzel-x. */
  runningTitle: string;
  doneTitle: string;
  /** The disabled footer button while it runs, e.g. Installing…. */
  running: string;
  /** What will change, e.g. the plugin's version and source, shown in the confirmation. */
  details?: ReactNode;
  /** The confirming button: the verb, e.g. Install. */
  action: string;
  /** The committing button is red: the change removes something. */
  destructive?: boolean;
  /** Run it, telling the whole list of steps each time one changes. A failed run may be started again. */
  run: (report: (phases: Phase[]) => void, cancellable: (cancel?: () => void) => void) => Promise<unknown>;
};
/** The person cancelled while the operation was still read-only. */
export class OperationCancelled extends Error {}
/** A failed write that needs a person to reconcile its outcome before they can confirm it again. */
export class OperationRecoveryRequired extends Error {
  constructor(
    message: string,
    readonly recovery: { message: string; help: string; action: string; confirm: string; clear: () => void },
  ) {
    super(message);
  }
}
type Driven = { driven?: DrivenOperation };
type FailedRun = {
  stage: "failed";
  call: SchemaOperationCall;
  phases: Phase[];
  error: string;
  tracked?: true;
  outcomeUnknown?: true;
  recovery?: OperationRecoveryRequired["recovery"];
} & Driven;
export type OperationRun =
  | { stage: "idle" }
  | ({ stage: "confirm"; call: SchemaOperationCall } & Driven)
  | ({
      stage: "running";
      call: SchemaOperationCall;
      phases: Phase[];
      task: string | null;
      tracked?: true;
      cancel?: () => void;
    } & Driven)
  | ({ stage: "done"; call: SchemaOperationCall; phases: Phase[]; result: unknown; tracked?: true } & Driven)
  | FailedRun
  | ({ stage: "attention"; call: SchemaOperationCall; phases: Phase[]; error: string; tracked: true } & Driven);

/** What a head reports for one step; anything else in a `phase` event is ignored. */
export function parsePhase(data: Record<string, unknown>): Phase | null {
  const states: PhaseState[] = ["pending", "running", "done", "warn", "skipped", "failed"];
  const { id, label, state, detail } = data;
  if (typeof id !== "string" || typeof label !== "string" || !states.includes(state as PhaseState)) return null;
  return { id, label, state: state as PhaseState, ...(typeof detail === "string" && detail ? { detail } : {}) };
}

/** `phases` with `phase` told: a later report of a known step replaces it in place, a new one goes last. */
export function mergePhase(phases: Phase[], phase: Phase): Phase[] {
  return phases.some((entry) => entry.id === phase.id)
    ? phases.map((entry) => (entry.id === phase.id ? { ...entry, ...phase } : entry))
    : [...phases, phase];
}

let current: OperationRun = { stage: "idle" };
let hiddenProgress: SchemaOperationCall | undefined;
const dismissedDrivenIdentities = new Set<string>();
let opener: HTMLElement | null = null;
const listeners = new Set<() => void>();
const set = (next: OperationRun) => {
  if (next.stage === "idle" || next.call !== hiddenProgress) hiddenProgress = undefined;
  current = next;
  for (const listener of listeners) listener();
};
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};

export const useOperationRun = (): OperationRun => useSyncExternalStore(subscribe, () => current);

/** Hiding progress changes its presentation only, across route changes and operation-dialog hosts. */
export const isOperationProgressHidden = (run: OperationRun): boolean =>
  run.stage !== "idle" && run.call === hiddenProgress;

export function setOperationProgressHidden(run: OperationRun, hidden: boolean) {
  if (run.stage === "idle" || current.stage === "idle" || current.call !== run.call) return;
  if (hidden && current.stage !== "running") return;
  hiddenProgress = hidden ? run.call : undefined;
  set({ ...current });
}

/** A dismissed receipt must not be reoffered by a component remount in the same page. */
export const wasDrivenOperationDismissed = (identity: string): boolean => dismissedDrivenIdentities.has(identity);

// A disconnected restart may still be running. Keep its outcome visible until the person explicitly closes it;
// every entry point shares this guard, including footer contributions and already-driven writes.
export const restartOutcomeUnconfirmed = (run: OperationRun): boolean =>
  (run.stage === "failed" && run.outcomeUnknown === true) ||
  (run.stage === "done" &&
    run.call.path === "/system/daemon/restart" &&
    daemonRestartResult(run.result) === "daemon.restartUnknown");

const outcomeUnconfirmed = () => restartOutcomeUnconfirmed(current);

// A plugin view's write asks in plain words (ADR 0186): its values labelled, the exact command folded away. The mark
// lives beside the call, not in it, so the server-built call stays as the server built it.
const plainCalls = new WeakSet<SchemaOperationCall>();
const saveOnClick = new WeakMap<SchemaOperationCall, boolean>();

/** Mark `call` as a plugin view's write; one the server offers to save on click starts with that box checked. */
export function plainCall<T extends SchemaOperationCall>(call: T): T {
  plainCalls.add(call);
  if (call.consent === "offer" && !saveOnClick.has(call)) saveOnClick.set(call, true);
  return call;
}

export const isPlainCall = (call: SchemaOperationCall): boolean => plainCalls.has(call);

/** Whether the person kept "Save on click from now on" checked when they confirmed `call`. */
export const saveOnClickChosen = (call: SchemaOperationCall): boolean => saveOnClick.get(call) === true;

export function chooseSaveOnClick(call: SchemaOperationCall, chosen: boolean): void {
  if (call.consent === "offer") saveOnClick.set(call, chosen);
}

/** A typed string longer than this is shortened in the confirmation, where "Show all" reveals it in full. */
export const LONG_FORM_VALUE = 2000;

/** Whether a write is being asked about or running, or its outcome is still unknown: a click save waits (ADR 0186). */
export function writeRunning(): boolean {
  if (outcomeUnconfirmed()) return true;
  return current.stage !== "idle" && current.stage !== "done" && current.stage !== "failed";
}

/** Ask the person to confirm `call`; nothing runs yet. Ignored while another write is being asked about or running. */
export function requestOperation(call: SchemaOperationCall): boolean {
  if (writeRunning()) return false;
  opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  set({ stage: "confirm", call });
  return true;
}

/** Ask the person to confirm `call` and settle with its result; fails when they cancel or it ends failed. */
export function confirmOperation(call: SchemaOperationCall): Promise<unknown> {
  if (!requestOperation(call)) return Promise.reject(new Error("Another change is being confirmed or running"));
  return new Promise((resolve, reject) => {
    let error = "Cancelled";
    const listener = () => {
      if (current.stage === "done" && current.call === call) {
        listeners.delete(listener);
        resolve(current.result);
        return;
      }
      if (current.stage === "failed" && current.call === call) error = current.error;
      else if (current.stage === "idle" || current.call !== call) {
        listeners.delete(listener);
        reject(new Error(error));
      }
    };
    listeners.add(listener);
  });
}

/** Ask the person to confirm a write the app drives (`driven`); nothing runs until they choose its action. */
export function requestDrivenOperation(
  call: SchemaOperationCall,
  driven: DrivenOperation,
  blocked?: OperationRecoveryRequired,
): boolean {
  if (outcomeUnconfirmed()) return false;
  if (current.stage !== "idle" && current.stage !== "done" && current.stage !== "failed") return false;
  opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  set(
    blocked
      ? { stage: "failed", call, driven, phases: [], error: blocked.message, tracked: true, recovery: blocked.recovery }
      : { stage: "confirm", call, driven },
  );
  return true;
}

/** Clear the recovery receipt belonging to the visible outcome, then ask again before sending any write. */
export function recoverOperation(expected: FailedRun): void {
  if (current !== expected || !expected.recovery) return;
  try {
    expected.recovery.clear();
  } catch (error) {
    set({ ...expected, error: error instanceof Error ? error.message : String(error) });
    return;
  }
  set({ stage: "confirm", call: expected.call, driven: expected.driven });
}

/**
 * Show a driven write that is already under way, e.g. one resumed at its restart after the page reloaded: the
 * dialog opens in its progress view, never asking again.
 */
export function resumeDrivenOperation(call: SchemaOperationCall, driven: DrivenOperation): Promise<void> | null {
  if (current.stage !== "idle") return null;
  opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  set({ stage: "confirm", call, driven });
  return startDriven();
}

/** Run the confirmed (or failed) driven write: one click starts one run, its steps shown as it reports them. */
/** Whether `call` is still the write that runs: a reset or another write never gets this one's outcome. */
const stillRunning = (call: SchemaOperationCall) => {
  const now = getRun();
  return now.stage === "running" && now.call === call;
};

async function startDriven(): Promise<void> {
  if (current.stage !== "confirm" && current.stage !== "failed" && current.stage !== "attention") return;
  const { call, driven } = current;
  if (!driven) return;
  let phases: Phase[] = [];
  let cancel: (() => void) | undefined;
  const report = (next: Phase[]) => {
    phases = next;
    if (stillRunning(call)) set({ stage: "running", call, phases, task: null, tracked: true, driven, cancel });
  };
  set({ stage: "running", call, phases, task: null, tracked: true, driven });
  try {
    const result = await driven.run(report, (action) => {
      cancel = action;
      report(phases);
    });
    if (stillRunning(call)) set({ stage: "done", call, phases: settle(phases), result, tracked: true, driven });
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    // Nothing is known to be wrong when hz has not come back yet: the person decides to keep waiting.
    const attention = error instanceof Error && (error as { attention?: boolean }).attention === true;
    if (stillRunning(call)) {
      const outcome = { call, phases, error: message, tracked: true as const, driven };
      if (error instanceof OperationCancelled) {
        set({ stage: "confirm", call, driven });
        dismissOperation();
      } else if (error instanceof OperationRecoveryRequired)
        set({ stage: "failed", ...outcome, recovery: error.recovery });
      else set({ stage: attention ? "attention" : "failed", ...outcome });
    }
  }
}

/** Close the confirmation, or the outcome; a running operation can't be closed, it can't be stopped safely. */
export function dismissOperation(): void {
  if (current.stage === "running") return;
  if (current.stage === "confirm" && current.driven?.identity) dismissedDrivenIdentities.add(current.driven.identity);
  set({ stage: "idle" });
  // The focus goes back to the button that asked.
  const back = opener;
  opener = null;
  window.setTimeout(() => back?.isConnected && back.focus());
}

/** Start the confirmed write. A second call while it runs does nothing: one click starts one operation. */
export async function startOperation(onSettled: () => void): Promise<void> {
  if (outcomeUnconfirmed()) return;
  if (current.stage === "failed" && current.recovery) return;
  if (
    current.stage === "attention" ||
    ((current.stage === "confirm" || current.stage === "failed") && current.driven)
  ) {
    try {
      await startDriven();
    } finally {
      onSettled();
    }
    return;
  }
  if (current.stage !== "confirm" && current.stage !== "failed") return;
  const { call } = current;
  let phases: Phase[] = [];
  const timeout = call.path === "/system/daemon/restart" ? AbortSignal.timeout(30_000) : undefined;
  let confirmedFailure = false;
  set({ stage: "running", call, phases, task: null });
  try {
    const result = await stream<unknown>(
      call.path,
      call.query,
      ({ event, data }) => {
        if (current.stage !== "running") return;
        if (event === "error") confirmedFailure = true;
        if (event === "phase") {
          const phase = parsePhase(data);
          if (!phase) return;
          phases = mergePhase(phases, phase);
          set({ stage: "running", call, phases, task: null });
        } else if (event === "task" && typeof data.text === "string") {
          set({ stage: "running", call, phases, task: data.text });
        }
      },
      timeout,
      call.body,
    );
    set({ stage: "done", call, phases: settle(phases), result });
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    set({
      stage: "failed",
      call,
      phases,
      error: message,
      ...(timeout && !confirmedFailure ? { outcomeUnknown: true } : {}),
    });
  } finally {
    onSettled();
  }
}

/**
 * Show a write that another part of the app drives in the same dialog, with the steps it reports (`report` takes the
 * whole list each time): the update installs, restarts and reloads, so it can't be one streamed call. The person
 * already confirmed it where they asked; it is shown, never started or retried, here. Resolves or rejects as `run`.
 */
export async function trackOperation<T>(
  call: SchemaOperationCall,
  run: (report: (phases: Phase[]) => void) => Promise<T>,
): Promise<T> {
  if (current.stage === "confirm" || current.stage === "running" || outcomeUnconfirmed())
    throw new Error("Another write is running or its outcome is unconfirmed.");
  opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  let phases: Phase[] = [];
  set({ stage: "running", call, phases, task: null, tracked: true });
  try {
    const result = await run((next) => {
      phases = next;
      if (current.stage === "running" && current.call === call)
        set({ stage: "running", call, phases, task: null, tracked: true });
    });
    set({ stage: "done", call, phases: settle(phases), result, tracked: true });
    return result;
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    set({ stage: "failed", call, phases, error: message, tracked: true });
    throw error;
  }
}

/** A finished run has no step still running or waiting: whatever the head didn't finish is marked as it was. */
const settle = (phases: Phase[]): Phase[] =>
  phases.map((phase) =>
    phase.state === "running" || phase.state === "pending" ? { ...phase, state: "skipped" } : phase,
  );

/** The current snapshot, for comparing a dialog action with the run that displayed it. */
export const getRun = (): OperationRun => current;

/** Reset for tests. */
export function resetOperationRun(): void {
  dismissedDrivenIdentities.clear();
  set({ stage: "idle" });
}

const hosts: string[] = [];
const hostListeners = new Set<() => void>();

/** Whether this component is the first mounted dialog host: only that one draws the dialog, whatever else mounts. */
export function usePrimaryHost(): boolean {
  const id = useId();
  useEffect(() => {
    hosts.push(id);
    for (const listener of hostListeners) listener();
    return () => {
      hosts.splice(hosts.indexOf(id), 1);
      for (const listener of hostListeners) listener();
    };
  }, [id]);
  return useSyncExternalStore(
    (listener) => {
      hostListeners.add(listener);
      return () => {
        hostListeners.delete(listener);
      };
    },
    () => hosts[0] === id,
  );
}
