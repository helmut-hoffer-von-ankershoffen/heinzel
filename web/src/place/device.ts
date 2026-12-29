// What a request says of the device it comes from (ADR 0251): a random id this page made for itself, its time zone, and
// that somebody is at it. hz tells "at 7" and "here" by them. The id is no fingerprint: signing out throws it away.
import { screen } from "@/api/screen";

const OWN = "hz.device-id";
const OFF = "hz.place-off";
const GAVE = "hz.place-given";
const AT_IT_MS = 60_000;

type AppPlace = {
  /** The app's own id for this workspace, the same for its page and for what the app sends itself. */
  id?: string;
  now?: (ask: boolean) => Promise<unknown>;
  settings?: () => Promise<unknown>;
  /** A switch or a place changed at hz: the app on the workspace's own Mac asks it anew whether it may measure. */
  changed?: () => Promise<unknown>;
  /** What the system lets it do: "always", "open" (only while it is open), "no", "not-precise" or "not-asked"; null
   *  where nobody said yes to this workspace. */
  may?: () => Promise<unknown>;
  /** After a press: the system's question whether it may tell with the app closed, or its settings; then as `may`. */
  always?: () => Promise<unknown>;
};
type AppWindow = Window & { heinzelDesktop?: { clientFlavor?: string; place?: AppPlace } };

/** The app this page is in, as far as it can say where it is; an older app has none. */
export const appPlace = (): AppPlace | undefined => (window as AppWindow).heinzelDesktop?.place;
export const inAnApp = (): boolean => (window as AppWindow).heinzelDesktop?.clientFlavor === "native";

let forThisPage = "";
const fresh = (): string => {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
};

/** This device's own id: the app's, else one kept in this browser, else one for as long as the page is open. */
export function ownId(): string {
  const id = appPlace()?.id;
  if (id) return id;
  try {
    const kept = localStorage.getItem(OWN);
    if (kept) return kept;
    const made = fresh();
    localStorage.setItem(OWN, made);
    return made;
  } catch {
    forThisPage ||= fresh();
    return forThisPage;
  }
}

/** Signing out: this browser is a new device from now on. */
export function forgetOwnId(): void {
  forThisPage = "";
  try {
    localStorage.removeItem(OWN);
    localStorage.removeItem(OFF);
    localStorage.removeItem(GAVE);
  } catch {
    // nothing was kept
  }
}

const mark = (key: string) => ({
  get: (): boolean => {
    try {
      return localStorage.getItem(key) === "1";
    } catch {
      return false;
    }
  },
  set: (on: boolean): void => {
    try {
      if (on) localStorage.setItem(key, "1");
      else localStorage.removeItem(key);
    } catch {
      // hz keeps the switch as well
    }
  },
});

/** Whether nothing is measured here until a press: “Know where I am” is off, or the place was forgotten. Kept here
 *  too: hz may know the page by a new key. */
export const switchedOff = mark(OFF);
/** Whether hz has a place from here, so that a no that comes later must reach it. */
export const gaveOne = mark(GAVE);

/** Tell the app, if this is one, that hz may want another thing of it than before. */
export const tellTheApp = (): void => void appPlace()?.changed?.();

let touchedAt = Number.NEGATIVE_INFINITY;
export function noteTouch(now: number = Date.now()): void {
  touchedAt = now;
}
if (typeof window !== "undefined")
  for (const event of ["pointerdown", "keydown"])
    window.addEventListener(event, (input) => input.isTrusted && noteTouch(), { capture: true, passive: true });

/** The time zone of this device; "" where the browser doesn't tell. */
export function zone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone ?? "";
  } catch {
    return "";
  }
}

/** What goes along with every request. */
export function deviceHeaders(now: number = Date.now()): Record<string, string> {
  return {
    "X-Heinzel-Device": ownId(),
    "X-Heinzel-Clock": zone(),
    "X-Heinzel-Screen": screen(),
    ...(now - touchedAt < AT_IT_MS ? { "X-Heinzel-Touched": "1" } : {}),
  };
}
