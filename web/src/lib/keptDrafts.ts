// Unsent chat messages kept on this computer (`@/chat/durableDraft`): for a day, and gone when the person signs out.
import { nativeWorkspaces } from "@/layout/titlebar";
import { isLocalServer } from "./browser";

export const DRAFT_PREFIX = "hz.durable.composer.";
export const DRAFT_KEPT_MS = 24 * 3_600_000;

/**
 * Whether the page can know that it is this computer's own workspace: the Mac app on its own server. A browser at
 * `localhost` may be a tunnel to another computer, so it can't tell, and keeps a message in its tab only.
 */
export function keptOnDisk(): boolean {
  const desktop = (window as Window & { heinzelDesktop?: { remoteWorkspace?: boolean } }).heinzelDesktop;
  return isLocalServer() && nativeWorkspaces() !== undefined && desktop?.remoteWorkspace !== true;
}

const areas = (): Storage[] => {
  const found: Storage[] = [];
  for (const area of ["localStorage", "sessionStorage"] as const) {
    try {
      found.push(window[area]);
    } catch {
      // Storage blocked: nothing was kept there.
    }
  }
  return found;
};

function eachKept(visit: (area: Storage, key: string) => void): void {
  for (const area of areas()) {
    try {
      for (const key of Object.keys(area)) if (key.startsWith(DRAFT_PREFIX)) visit(area, key);
    } catch {
      // Storage blocked: nothing was kept there.
    }
  }
}

/** Forget every kept message, in this tab and on disk. */
export function forgetDrafts(): void {
  eachKept((area, key) => area.removeItem(key));
  try {
    for (const key of [POINT_DRAFT, LEFT_REASONS]) sessionStorage.removeItem(key);
  } catch {
    // No storage, nothing kept.
  }
}

/** Where "Suggest a change" keeps its one draft for this tab: its words, and a picture of the page. */
export const POINT_DRAFT = "hz.point.draft";
/** Where the chat keeps, for this tab, why the messages one left got no answer (`@/chat/leftTurns`). */
export const LEFT_REASONS = "hz.chat.left";

/** Remove what stands on disk for longer than a day, whatever chat it belongs to. */
export function expireDrafts(now: number = Date.now()): void {
  eachKept((area, key) => {
    if (area !== localStorage) return;
    try {
      const { saved_at, unsent } = (JSON.parse(area.getItem(key) ?? "null") ?? {}) as Record<string, unknown>;
      // Sent, and hz never got it: it is nowhere else, and never goes without a word (`@/chat/keptMessages`).
      if (typeof saved_at === "number" && now - saved_at > DRAFT_KEPT_MS && unsent !== true) area.removeItem(key);
    } catch {
      // Not ours to read; the chat that owns it says so when it opens.
    }
  });
}

const forgets = new Set<() => void>();
/** What else a page keeps in its memory for one person: forgotten with the messages. */
export const onSignOut = (forget: () => void): void => void forgets.add(forget);

let signedOut = false;
/** Said at every change of who is signed in: while nobody is, a message on its way is not written down again. */
export function noteSignIn(signedIn: boolean): void {
  if (!signedIn) {
    forgetDrafts();
    for (const forget of forgets) forget();
  }
  signedOut = !signedIn;
}
export const writingStopped = (): boolean => signedOut;
