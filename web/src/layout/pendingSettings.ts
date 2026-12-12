// Settings that need a restart wait here until one "Restart and apply" writes them all in one request and restarts
// once. The list outlives a settings page and the dialog itself ("Keep for later"), but not a reload of the app.
import { useSyncExternalStore } from "react";
import { api, unwrap } from "@/api/client";
import { carryAcrossRestarts, type ExpectedSetting } from "@/features/runtime/lifecycle/controller";

export type PendingSetting = {
  /** `section.key`, as `hz system config set` names it. */
  key: string;
  title: string;
  /** The chosen value as its control holds it; null resets it to its default. */
  value: unknown;
  /** What the batch write sends: TOML text, or null to remove the user's value. */
  text: string | null;
  /** The server value (as JSON) the change was made against; a different one later means it changed elsewhere. */
  over: string;
  /** What the restarted server must report as loaded; null for a secret, which it never reports. */
  expected: ExpectedSetting | null;
};

type State = {
  changes: PendingSetting[];
  /** Keys whose change was dropped because the value changed elsewhere meanwhile. */
  dropped: string[];
  /** A batch write is under way: its own refetch must not count as a change elsewhere. */
  saving: boolean;
  /** The batch was written; the changes wait only for the restart. */
  saved: boolean;
};

const empty: State = { changes: [], dropped: [], saving: false, saved: false };
let state = empty;
const listeners = new Set<() => void>();

function update(next: Partial<State>) {
  state = { ...state, ...next };
  for (const listener of listeners) listener();
}

export const pendingSettings = {
  get: () => state,
  subscribe(listener: () => void) {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
  /** Make `change` pending, or drop it when it goes back to the value in effect. */
  stage(change: PendingSetting, current: unknown) {
    const others = state.changes.filter((item) => item.key !== change.key);
    const back = JSON.stringify(change.value ?? null) === JSON.stringify(current ?? null);
    const existing = state.changes.find((item) => item.key === change.key);
    const next = back ? others : [...others, { ...change, over: existing?.over ?? change.over }];
    // A new change after a deferred save is a new batch: it has not been written yet.
    update({ changes: next, dropped: state.dropped.filter((key) => key !== change.key), saved: false });
  },
  unstage(key: string) {
    update({ changes: state.changes.filter((item) => item.key !== key) });
  },
  /** A row or the dialog saw the server value of `key`: a pending change made against another one is dropped. */
  observe(key: string, server: string) {
    if (state.saving || state.saved) return;
    const change = state.changes.find((item) => item.key === key);
    if (!change || change.over === server) return;
    update({
      changes: state.changes.filter((item) => item.key !== key),
      dropped: state.dropped.includes(key) ? state.dropped : [...state.dropped, key],
    });
  },
  /** The setting is now controlled elsewhere (environment, project file): its change can't apply, so it goes. */
  drop(key: string) {
    if (!state.changes.some((item) => item.key === key)) return;
    update({
      changes: state.changes.filter((item) => item.key !== key),
      dropped: state.dropped.includes(key) ? state.dropped : [...state.dropped, key],
    });
  },
  discard() {
    update({ changes: [], saving: false, saved: false });
  },
  /** Write every pending change in one request; a failed write leaves them pending and watched again. */
  async save(write: (changes: PendingSetting[]) => Promise<unknown>) {
    const changes = state.changes;
    if (changes.length === 0) return;
    update({ saving: true });
    try {
      await write(changes);
      update({ saving: false, saved: true });
    } catch (error) {
      update({ saving: false });
      throw error;
    }
  },
  /** The restarted server loaded them: nothing is pending any more. */
  applied() {
    update({ changes: [], saving: false, saved: false });
  },
  /** For tests: forget everything. */
  reset() {
    state = empty;
    for (const listener of listeners) listener();
  },
};

export function usePendingSettings(): State {
  return useSyncExternalStore(pendingSettings.subscribe, pendingSettings.get, pendingSettings.get);
}

/** The batch request: `KEY=VALUE` for a value, the key alone for a removal. */
export function batchOf(changes: PendingSetting[]): { assign: string[]; unset: string[] } {
  return {
    assign: changes.filter((item) => item.text !== null).map((item) => `${item.key}=${item.text}`),
    unset: changes.filter((item) => item.text === null).map((item) => item.key),
  };
}

// A restart asked for elsewhere (plugins, an install, an update) writes the waiting changes first, so none is lost.
carryAcrossRestarts({
  async save() {
    if (state.saved) return;
    await pendingSettings.save((changes) =>
      unwrap(api.POST("/system/config/set-many", { params: { query: { ...batchOf(changes), scope: "user" } } })),
    );
  },
  done() {
    // A change staged after the write still waits.
    if (state.saved) pendingSettings.applied();
  },
});
