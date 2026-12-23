// The session token `hz ui` opens the app with (ADR 0039): it arrives in the URL fragment, which never reaches a
// server, and is kept in sessionStorage for this tab only. No cookie: another site can't make the browser send it.
// A paired device's token (ADR 0046) lives in localStorage, so the installed app reopens from the Dock without a link;
// the session token, when there is one, comes first.
import { forgetDrafts } from "@/lib/keptDrafts";

const KEY = "hz.token";
export const DEVICE_KEY = "hz.device";
/** How every paired browser's own key begins (`PREFIX` in `heinzel.modules.system.client._devices`). */
const DEVICE_PREFIX = "hzd_";

/** Take the token from `#token=…` into sessionStorage, drop it from the address bar, and return it. */
export function adoptToken(location: Location = window.location, history: History = window.history): string | null {
  const fragment = new URLSearchParams(location.hash.replace(/^#/, ""));
  const fresh = fragment.get("token");
  if (fresh) {
    sessionStorage.setItem(KEY, fresh);
    notifyAuthorityChange();
    fragment.delete("token");
    const rest = fragment.toString();
    history.replaceState(history.state, "", `${location.pathname}${location.search}${rest ? `#${rest}` : ""}`);
  }
  return sessionStorage.getItem(KEY);
}

/**
 * A new `#token=…` arriving later (e.g. after `hz ui` restarted, or the Mac menu bar window loading its kept page
 * again with a fresh token) replaces the stored one and starts the page afresh. A fragment-only change does not reload
 * the page by itself, so without this the page would keep its old state and never say "ready" again.
 */
export function followTokenLinks(target: Window = window, reload: () => void = () => target.location.reload()): void {
  target.addEventListener("hashchange", () => {
    if (new URLSearchParams(target.location.hash.replace(/^#/, "")).has("token")) {
      adoptToken(target.location, target.history);
      reload();
    }
  });
}

/** The session token of this tab; none in an app reopened from the Dock. */
export function sessionToken(): string | null {
  return sessionStorage.getItem(KEY);
}

/**
 * The session token if it came with a sign-in link, which may be handed on. None for a browser's own key, wherever it
 * is kept: whoever opened a link with it would be that browser, for as long as it is paired.
 */
export function linkSession(): string | null {
  const session = sessionToken();
  return session && session !== deviceToken() && !session.startsWith(DEVICE_PREFIX) ? session : null;
}

/** Forget this tab's session token, e.g. once `hz ui` started again and no longer knows it. */
export function dropSessionToken(): void {
  sessionStorage.removeItem(KEY);
  notifyAuthorityChange();
}

/** This browser's device token, if it is paired. */
export function deviceToken(): string | null {
  try {
    return localStorage.getItem(DEVICE_KEY);
  } catch {
    return null;
  }
}

export function token(): string | null {
  return sessionToken() ?? deviceToken();
}

let lastAuthority: string | null | undefined;
let epoch = 0;
const authorityListeners = new Set<() => void>();

/** Non-secret cache identity. Compare the effective token even before a notification has been delivered. */
export function authorityEpoch(): number {
  const current = token();
  if (current !== lastAuthority) {
    lastAuthority = current;
    epoch += 1;
  }
  return epoch;
}

export function notifyAuthorityChange(): void {
  authorityEpoch();
  if (token() === null) forgetDrafts(); // signed out: what was typed here is not kept for the next person
  for (const listener of authorityListeners) listener();
}

export function subscribeAuthority(listener: () => void): () => void {
  authorityListeners.add(listener);
  window.addEventListener("storage", listener);
  window.addEventListener("focus", listener);
  return () => {
    authorityListeners.delete(listener);
    window.removeEventListener("storage", listener);
    window.removeEventListener("focus", listener);
  };
}
