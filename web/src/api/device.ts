// Pairing (ADR 0046): with the session token `hz ui` opened the tab with, ask once for a device token and keep it,
// so this browser, or the app installed from it, opens without a new link. `hz ui --devices` lists the paired ones.
import { nativeWorkspaces } from "@/layout/titlebar";
import {
  authorityEpoch,
  DEVICE_KEY,
  deviceToken,
  dropSessionToken,
  notifyAuthorityChange,
  sessionToken,
} from "./token";

type AppBridge = { clientFlavor?: string; clientOS?: string };

/** The system in words; an iPad's page calls itself a Mac, and only its touch screen tells the two apart. */
function systemName(agent: string, touchPoints: number): string {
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
 * A sign-in link next to an older pairing: forget a device token the host refuses, so `pairDevice` pairs again with
 * the link. Otherwise the next launch, without the link, would only have the refused token. Kept when unreachable.
 */
export async function dropStaleDevice(fetcher: typeof fetch = (request) => globalThis.fetch(request)): Promise<void> {
  const session = sessionToken();
  const device = deviceToken();
  if (!session || !device || session === device) return;
  try {
    const result = await fetcher(lifecycleRequest(device));
    if (result.status !== 401 || deviceToken() !== device) return;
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

/** Pair this browser if it isn't yet and this tab has a session token; whether it is paired afterwards. */
export async function pairDevice(fetcher: typeof fetch = (request) => globalThis.fetch(request)): Promise<boolean> {
  if (deviceToken()) return true;
  const session = sessionToken();
  if (!session) return false;
  try {
    const response = await fetcher(
      new Request(`${window.location.origin}/api/_web/device`, {
        method: "POST",
        headers: { Authorization: `Bearer ${session}`, "Content-Type": "application/json" },
        body: JSON.stringify({ name: deviceName() }),
      }),
    );
    if (!response.ok) return false;
    const { token } = (await response.json()) as { token?: string };
    if (!token) return false;
    localStorage.setItem(DEVICE_KEY, token);
    notifyAuthorityChange();
    return true;
  } catch {
    return false; // storage blocked or `hz ui` gone: the session token still works in this tab
  }
}

/** Unpair this browser: the server forgets its token, and so does this browser. */
export async function forgetDevice(fetcher: typeof fetch = (request) => globalThis.fetch(request)): Promise<void> {
  const device = deviceToken();
  if (!device) return;
  try {
    await fetcher(
      new Request(`${window.location.origin}/api/_web/device`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${device}` },
      }),
    );
  } finally {
    localStorage.removeItem(DEVICE_KEY);
    notifyAuthorityChange();
  }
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
