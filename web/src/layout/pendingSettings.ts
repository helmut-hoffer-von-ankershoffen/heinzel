// Settings that need a restart wait here until one "Restart and apply" writes them all in one request and restarts
// once. The list outlives a settings page and the dialog itself ("Use at next restart"), and a reload of the page (hz's own
// update, the person's, a restart of the Mac app): it is kept in the tab's session storage, as the composer's text
// is, with the same limits. A secret is never stored: while one waits, the page holds its reload instead.
import { useSyncExternalStore } from "react";
import { api, unwrap } from "@/api/client";
import { carryAcrossRestarts, type ExpectedSetting } from "@/features/runtime/lifecycle/controller";
import { registerReloadHold } from "@/features/runtime/updates/work";

export type PendingSetting = {
  /** `section.key`, as `hz system config set` names it. */
  key: string;
  title: string;
  destination?: string;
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

const STORAGE_KEY = "hz.pending-settings.v1";
/** The same limits as the composer's saved text: one text is at most 4000 characters, and the whole is bounded. */
const MAX_TEXT = 4000;
const MAX_CHANGES = 50;
const MAX_STORED = 64_000;

function plain(value: unknown, depth = 0): boolean {
  if (value === undefined) return true; // a reset to the default: JSON leaves it out and the restore reads it back so
  if (value === null || ["string", "number", "boolean"].includes(typeof value)) return true;
  if (depth > 6 || typeof value !== "object") return false;
  const parts = Array.isArray(value) ? value : Object.values(value as object);
  return parts.length <= 200 && parts.every((part) => plain(part, depth + 1));
}

function isSetting(value: unknown): value is PendingSetting {
  if (!value || typeof value !== "object") return false;
  const item = value as Partial<PendingSetting>;
  const expected = item.expected as Partial<ExpectedSetting> | null | undefined;
  return (
    typeof item.key === "string" &&
    /^[A-Za-z0-9_.-]{1,200}$/.test(item.key) &&
    typeof item.title === "string" &&
    item.title.length <= 200 &&
    (item.destination === undefined || (typeof item.destination === "string" && item.destination.length <= 200)) &&
    (item.text === null || (typeof item.text === "string" && item.text.length <= MAX_TEXT)) &&
    typeof item.over === "string" &&
    item.over.length <= MAX_TEXT &&
    plain(item.value) &&
    !!expected &&
    typeof expected.section === "string" &&
    typeof expected.key === "string" &&
    plain(expected.value)
  );
}

/** What this tab kept: only a whole, plain record counts; anything else is as if nothing was kept. */
function restore(): Pick<State, "changes"> {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (raw === null || raw.length > MAX_STORED) return { changes: [] };
    const record = JSON.parse(raw) as { version?: unknown; changes?: unknown };
    if (record.version !== 1 || !Array.isArray(record.changes) || record.changes.length > MAX_CHANGES)
      return { changes: [] };
    const changes = record.changes as unknown[];
    return changes.every(isSetting) ? { changes } : { changes: [] };
  } catch {
    return { changes: [] };
  }
}

/** False when the tab could not keep them: the page then holds its reload (see below). */
let kept = true;

function remember(next: State) {
  // A secret's change never reaches the storage (its `expected` is null); it holds the reload instead. Written
  // changes wait only for the restart and are in the configuration: nothing is lost with them.
  const waiting = next.saved ? [] : next.changes.filter((change) => change.expected !== null);
  // Only what `restore` will accept is stored (a text over the limit, a long list are not): the rest holds the reload.
  const storable = waiting.filter((change) => isSetting(JSON.parse(JSON.stringify(change))));
  try {
    if (storable.length === 0) {
      sessionStorage.removeItem(STORAGE_KEY);
      kept = waiting.length === 0;
      return;
    }
    const encoded = JSON.stringify({ version: 1, changes: storable });
    if (encoded.length > MAX_STORED) throw new Error("too large");
    sessionStorage.setItem(STORAGE_KEY, encoded);
    kept = storable.length === waiting.length && sessionStorage.getItem(STORAGE_KEY) === encoded;
  } catch {
    kept = false;
  }
}

const empty: State = { changes: [], dropped: [], saving: false, saved: false };
let state: State = { ...empty, ...restore() };
const listeners = new Set<() => void>();

function update(next: Partial<State>) {
  state = { ...state, ...next };
  remember(state);
  for (const listener of listeners) listener();
}

// An automatic update reloads the page when nothing holds it. What could not be stored (a secret, a full tab) holds it.
registerReloadHold(
  () => !state.saved && state.changes.length > 0 && (!kept || state.changes.some((change) => change.expected === null)),
);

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
    kept = true;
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

/** Save the waiting batch once, whether the requested restart came from Settings or another control. */
export async function savePendingSettings() {
  if (state.saved) return;
  await pendingSettings.save((changes) =>
    unwrap(api.POST("/system/config/set-many", { params: { query: { ...batchOf(changes), scope: "user" } } })),
  );
}

// A restart asked for elsewhere (plugins, an install, an update) writes the waiting changes first.
carryAcrossRestarts({
  save: savePendingSettings,
  done() {
    // A change staged after the write still waits.
    if (state.saved) pendingSettings.applied();
  },
});
