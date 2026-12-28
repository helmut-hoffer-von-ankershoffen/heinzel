// Pairing (ADR 0046): with the session token `hz ui` opened the tab with, ask once for a device token and keep it,
// so this browser, or the app installed from it, opens without a new link. `hz ui --devices` lists the paired ones.
import { useSyncExternalStore } from "react";
import { nativeMobileWorkspace, nativeWorkspaces } from "@/layout/titlebar";
import { forgetOwnId } from "@/place/device";
import {
  authorityEpoch,
  DEVICE_KEY,
  deviceToken,
  dropSessionToken,
  linkSession,
  notifyAuthorityChange,
  sessionToken,
  subscribeAuthority,
} from "./token";

type AppBridge = { clientFlavor?: string; clientOS?: string };

/** The system in words; an iPad's page calls itself a Mac, and only its touch screen tells the two apart. */
export function systemName(
  agent: string = navigator.userAgent,
  touchPoints: number = navigator.maxTouchPoints ?? 0,
): string {
  if (/iPhone|iPod/.test(agent)) return "iPhone";
  if (/iPad/.test(agent) || (/Macintosh/.test(agent) && touchPoints > 1)) return "iPad";
  if (/Android/.test(agent)) return "Android";
  if (/Mac OS X|Macintosh/.test(agent)) return "macOS";
  return /Linux/.test(agent) ? "Linux" : "another system";
}

/**
 * What this is, in words, for `hz ui --devices`: no fingerprint, just the Heinzel app or the browser, the system and
 * the mode. The app says itself which system it runs on.
 */
export function deviceName(
  agent: string = navigator.userAgent,
  touchPoints: number = navigator.maxTouchPoints ?? 0,
  app: AppBridge | undefined = (window as Window & { heinzelDesktop?: AppBridge }).heinzelDesktop,
): string {
  if (app?.clientFlavor) {
    const system = { iOS: "iPhone", iPadOS: "iPad" }[app.clientOS ?? ""] ?? app.clientOS;
    return `Heinzel app on ${system ?? systemName(agent, touchPoints)}`;
  }
  const browser = /Edg(?:iOS|A)?\//.test(agent)
    ? "Edge"
    : /Chrome\/|CriOS\//.test(agent)
      ? "Chrome"
      : /Firefox\/|FxiOS\//.test(agent)
        ? "Firefox"
        : /Safari\//.test(agent)
          ? "Safari"
          : "A browser";
  const installed = window.matchMedia?.("(display-mode: standalone)").matches ? " (installed)" : "";
  return `${browser} on ${systemName(agent, touchPoints)}${installed}`;
}

/**
 * On a phone or another computer, a paired browser lets go of the link's token: with it, this tab would still get in
 * after the device was removed. On hz's own computer, and in the apps, which manage it themselves, it stays.
 */
function keepOnlyDevice(): void {
  const host = window.location.hostname;
  if (["127.0.0.1", "localhost", "[::1]"].includes(host) || nativeWorkspaces() || nativeMobileWorkspace()) return;
  dropSessionToken();
}

/** The session and device already told to the host and when: once is enough, but a page in use says it now and then. */
let told = { who: "", at: 0 };
const TELL_AGAIN_MS = 12 * 3_600_000;

/**
 * Tell the host which paired device this page is, beside the session it calls with: removing the device then ends that
 * session too, and using the session counts as using the device. An older host doesn't know the question; nothing
 * depends on the answer.
 */
async function tellDevice(session: string, device: string, fetcher: typeof fetch): Promise<void> {
  if (told.who === `${session} ${device}` && Date.now() - told.at < TELL_AGAIN_MS) return;
  const answer = await fetcher(
    new Request(`${window.location.origin}/api/_web/device`, {
      method: "PUT",
      headers: { Authorization: `Bearer ${session}`, "Content-Type": "application/json" },
      body: JSON.stringify({ token: device }),
      signal: AbortSignal.timeout(5000),
    }),
  );
  if (answer.ok) told = { who: `${session} ${device}`, at: Date.now() };
}

/** Keep telling it: a native app replaces this page's session in place when the host started again. */
export function followSessions(fetcher: typeof fetch = (request) => globalThis.fetch(request)): () => void {
  return subscribeAuthority(() => {
    const session = sessionToken();
    const device = deviceToken();
    if (session && device && session !== device) void tellDevice(session, device, fetcher).catch(() => undefined);
  });
}

/** An access token for an agent that goes with this device, or that nobody knows where it was made. */
export type DeviceHoldings = {
  /** Whether it is the sign-in the Mac app shares through iCloud, so other devices go with it. */
  shared?: boolean;
  tokens: { actor: string; scope: string }[];
  unknown: { actor: string; scope: string }[];
};

/** What removing this device takes along, for the question before it; null when the host can't say. */
export async function deviceHoldings(
  fetcher: typeof fetch = (request) => globalThis.fetch(request),
): Promise<DeviceHoldings | null> {
  const device = deviceToken();
  if (!device) return null;
  try {
    const answer = await fetcher(
      new Request(`${window.location.origin}/api/_web/device`, {
        headers: { Authorization: `Bearer ${device}`, Accept: "application/json" },
        cache: "no-store",
        signal: AbortSignal.timeout(5000),
      }),
    );
    return answer.ok ? ((await answer.json()) as DeviceHoldings) : null;
  } catch {
    return null;
  }
}

let linkMade: { session: string; token: string; at: number } | undefined;
/** A link nobody opened ends after an hour, so one that is still on screen is made again halfway. */
export const LINK_AGAIN_MS = 30 * 60_000;

/**
 * The token for a sign-in link this person hands on: one of its own, so removing the device that uses it signs nobody
 * else out. The same one for a while; the link this page was opened with when an older host can't make one. "" in a
 * browser that only has its own key: that makes no link and is never in one. Throws the host's words when it says why
 * there can't be another.
 */
export async function linkToken(fetcher: typeof fetch = (request) => globalThis.fetch(request)): Promise<string> {
  const session = linkSession();
  if (!session) return "";
  if (linkMade?.session === session && Date.now() - linkMade.at < LINK_AGAIN_MS) return linkMade.token;
  let answer: Response;
  try {
    answer = await fetcher(
      new Request(`${window.location.origin}/api/_web/link`, {
        method: "POST",
        headers: { Authorization: `Bearer ${session}` },
        signal: AbortSignal.timeout(5000),
      }),
    );
  } catch {
    return session; // unreachable: this page's own link works as it always did
  }
  const said = (await answer.json().catch(() => null)) as { token?: unknown; error?: unknown } | null;
  if (answer.status === 409 && typeof said?.error === "string") throw new Error(said.error);
  if (!answer.ok || typeof said?.token !== "string" || !said.token) return session;
  linkMade = { session, token: said.token, at: Date.now() };
  return said.token;
}

/**
 * A sign-in link next to an older pairing: forget a device token the host refuses, so `pairDevice` pairs again with
 * the link. Otherwise the next launch, without the link, would only have the refused token. Kept when unreachable.
 */
export async function dropStaleDevice(fetcher: typeof fetch = (request) => globalThis.fetch(request)): Promise<void> {
  const session = sessionToken();
  const device = deviceToken();
  if (!session || !device || session === device) return;
  try {
    const result = await fetcher(lifecycleRequest(device));
    if (deviceToken() !== device) return;
    if (result.ok) {
      await tellDevice(session, device, fetcher);
      keepOnlyDevice();
    }
    if (result.status !== 401) return;
    localStorage.removeItem(DEVICE_KEY);
    notifyAuthorityChange();
  } catch {
    // Not reachable, or storage blocked: keep the pairing.
  }
}

/** The authenticated status request that tells whether the host still takes `bearer`. */
function lifecycleRequest(bearer: string): Request {
  return new Request(new URL("/api/lifecycle", window.location.origin), {
    headers: { Authorization: `Bearer ${bearer}`, Accept: "application/json" },
    mode: "same-origin",
    redirect: "error",
    cache: "no-store",
    credentials: "omit",
    signal: AbortSignal.timeout(5000),
  });
}

/** Why the host would not pair this page ("" when it gave no reason); null while nothing is wrong. */
let unpaired: string | null = null;
const unpairedListeners = new Set<() => void>();
function setUnpaired(reason: string | null): void {
  if (unpaired === reason) return;
  unpaired = reason;
  for (const listener of unpairedListeners) listener();
}

/** Whether the host refused to pair this page, and why: its sign-in then ends after an hour. */
export function usePairingRefused(): string | null {
  return useSyncExternalStore(
    (listener) => {
      unpairedListeners.add(listener);
      return () => unpairedListeners.delete(listener);
    },
    () => unpaired,
  );
}

/** Pair this browser if it isn't yet and this tab has a session token; whether it is paired afterwards. */
export async function pairDevice(fetcher: typeof fetch = (request) => globalThis.fetch(request)): Promise<boolean> {
  if (deviceToken()) return true;
  // Not with a device's own key, as the phone app signs in: that one is paired already, and the host would refuse.
  const session = linkSession();
  if (!session) return false;
  try {
    const response = await fetcher(
      new Request(`${window.location.origin}/api/_web/device`, {
        method: "POST",
        headers: { Authorization: `Bearer ${session}`, "Content-Type": "application/json" },
        body: JSON.stringify({ name: deviceName() }),
      }),
    );
    if (!response.ok) {
      if (response.status !== 409) return false; // only a refusal to pair says that this page ends after an hour
      const said = (await response.json().catch(() => null)) as { error?: unknown } | null;
      setUnpaired(typeof said?.error === "string" ? said.error : "");
      return false;
    }
    const paired = ((await response.json()) as { token?: string }).token;
    if (!paired) return false;
    setUnpaired(null);
    localStorage.setItem(DEVICE_KEY, paired);
    notifyAuthorityChange();
    keepOnlyDevice();
    return true;
  } catch {
    return false; // storage blocked or `hz ui` gone: the session token still works in this tab
  }
}

/** The host could not remove this browser, and says why. */
export class NotUnpaired extends Error {}

/**
 * Unpair this browser: the host forgets its token and ends its session, and only then so does this browser. When the
 * host couldn't, or didn't answer, this throws and the browser keeps its token to ask again.
 */
export async function forgetDevice(fetcher: typeof fetch = (request) => globalThis.fetch(request)): Promise<void> {
  const device = deviceToken();
  if (!device) return;
  const answer = await fetcher(
    // The device itself, not only this key: one shared through iCloud may just be getting a new one.
    new Request(`${window.location.origin}/api/_web/device?whole=true`, {
      method: "DELETE",
      headers: { Authorization: `Bearer ${device}` },
    }),
  );
  if (!answer.ok && answer.status !== 401) {
    const said = (await answer.json().catch(() => null)) as { error?: unknown } | null;
    throw new NotUnpaired(typeof said?.error === "string" ? said.error : "");
  }
  dropSessionToken();
  localStorage.removeItem(DEVICE_KEY);
  forgetOwnId();
  notifyAuthorityChange();
}

type SessionCheck = { epoch: number; device: string; done: Promise<void> };
let sessionCheck: SessionCheck | undefined;

/** Verify the session independently before acting on a resource refusal. Native recovery keeps its document mounted. */
export async function dropRefusedDevice(
  status: number,
  sent: string | null,
  fetcher?: typeof fetch,
  reload: () => void = () => location.reload(),
): Promise<void> {
  if (status !== 401 || !sent) return;
  await verifySession(sent, fetcher, () => {
    if (!nativeWorkspaces()) reload();
  });
}

async function verifySession(
  sent: string,
  fetcher: typeof fetch = (request) => globalThis.fetch(request),
  onSessionDropped?: () => void,
): Promise<void> {
  const session = sessionToken();
  const device = deviceToken();
  if (!device || sent !== (session ?? device)) return;
  const epoch = authorityEpoch();
  if (sessionCheck?.epoch === epoch && sessionCheck.device === device) return sessionCheck.done;

  const done = (async () => {
    try {
      const result = await fetcher(lifecycleRequest(sent));
      if (result.status !== 401 || authorityEpoch() !== epoch || deviceToken() !== device) return;
      if (session) {
        dropSessionToken();
        onSessionDropped?.();
      } else {
        localStorage.removeItem(DEVICE_KEY);
        notifyAuthorityChange();
      }
    } catch {
      // The verification request could not reach the workspace. Keep its credentials for recovery.
    }
  })();
  sessionCheck = { epoch, device, done };
  try {
    await done;
  } finally {
    if (sessionCheck?.done === done) sessionCheck = undefined;
  }
}

/** Check a launch token retained across a backend restart before the first workspace request. */
export async function dropStaleSession(fetcher?: typeof fetch): Promise<void> {
  const session = sessionToken();
  if (session && deviceToken()) await verifySession(session, fetcher);
}
