// Unsent chat messages kept on this computer (`@/chat/durableDraft`): for a day, and gone when the person signs out.
export const DRAFT_PREFIX = "hz.durable.composer.";
export const DRAFT_KEPT_MS = 24 * 3_600_000;

/** Forget every kept message, in this tab and on disk. */
export function forgetDrafts(): void {
  for (const area of [localStorage, sessionStorage]) {
    try {
      for (const key of Object.keys(area)) if (key.startsWith(DRAFT_PREFIX)) area.removeItem(key);
    } catch {
      // Storage blocked: nothing was kept.
    }
  }
}
