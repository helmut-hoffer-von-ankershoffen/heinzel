// What the desktop app must never be restarted over on its own, besides the open work of `work.ts`: someone typing,
// text left in a field, sound that plays, and a page in use in the app's built-in browser. A locked screen, an open
// window nobody touches and the visualizer listening to other apps' sound are not use.
import { appInUse } from "./work";

/** How long after the last key a person still counts as typing. */
export const TYPING_MS = 120_000;
/** How often the desktop is asked about its built-in browser while a restart is wanted. */
const ASK_MS = 5_000;
/** How long an answer may take, below `ASK_MS`: later it counts as in use. */
const ANSWER_MS = 4_000;
const TYPED = "hz.update.typedAt";
const TEXT =
  'textarea, [contenteditable="true"], input:not([type]), input:is([type="text"], [type="email"], [type="url"], [type="password"], [type="number"], [type="tel"])';

type Field = HTMLElement & { value?: string };
const content = (field: Field) => field.value ?? field.textContent ?? "";
/** Each edited field with what it held before the person changed it. */
const edited = new Map<Field, string>();
let before: { field: Field; text: string } | null = null;
let typedAt = 0;

const textField = (event: Event): Field | null =>
  event.target instanceof HTMLElement && event.target.matches(TEXT) ? event.target : null;

function focused(event: Event): void {
  const field = textField(event);
  if (field) before = { field, text: content(field) };
}

function changed(event: Event): void {
  const field = textField(event);
  if (field && !edited.has(field)) edited.set(field, before?.field === field ? before.text : "");
}

function submitted(event: Event): void {
  for (const field of edited.keys()) if ((event.target as Node | null)?.contains(field)) edited.delete(field);
}

function typed(): void {
  const now = Date.now();
  if (now - typedAt < 1_000) return;
  typedAt = now;
  try {
    sessionStorage.setItem(TYPED, String(now)); // the page reloads after an update, also under someone's hands
  } catch {
    // remembered until the reload only
  }
}

/** Notice typing and edited fields in this page from now on; returns how to stop. */
export function noticeTyping(): () => void {
  try {
    typedAt = Number(sessionStorage.getItem(TYPED)) || 0;
  } catch {
    typedAt = 0;
  }
  const seen = [
    ["keydown", typed],
    ["focusin", focused],
    ["input", changed],
    ["submit", submitted],
  ] as const;
  for (const [name, notice] of seen) document.addEventListener(name, notice, true);
  return () => {
    for (const [name, notice] of seen) document.removeEventListener(name, notice, true);
    edited.clear();
    before = null;
  };
}

function unsavedText(): boolean {
  for (const [field, text] of edited) {
    const now = content(field);
    if (!field.isConnected || now.trim() === "" || now === text) edited.delete(field);
  }
  return edited.size > 0;
}

function soundPlays(): boolean {
  if (appInUse()) return true;
  return [...document.querySelectorAll<HTMLMediaElement>("audio, video")].some(
    (media) => !media.paused && !media.muted,
  );
}

/** What of this page is in use now, so far as the page itself can tell; null when nothing is. */
export function pageUse(now = Date.now()): "typing" | "sound" | "text" | null {
  const since = now - typedAt;
  if (since >= 0 && since < TYPING_MS) return "typing";
  return soundPlays() ? "sound" : unsavedText() ? "text" : null;
}

export const pageInUse = (now = Date.now()): boolean => pageUse(now) !== null;

type Tab = { url?: string };
type Desktop = {
  /** Only this Mac's own workspace has it (never a remote one), and only in apps that can tell. */
  inUse?: () => Promise<boolean>;
  browser?: (request: { action: "tabs" }) => Promise<{ tabs?: Tab[] } | null>;
};

/** The question to this desktop; null where it has nothing the page can't see. */
function question(): (() => Promise<boolean>) | null {
  const desktop = (window as Window & { heinzelDesktop?: Desktop }).heinzelDesktop;
  if (typeof desktop?.inUse === "function") return desktop.inUse;
  const browser = desktop?.browser;
  if (typeof browser !== "function") return null;
  // An app from before `inUse` can't tell, so there a page open in the built-in browser counts as use.
  return async () => (await browser({ action: "tabs" }))?.tabs?.some((tab) => Boolean(tab.url)) ?? false;
}

/** An answer older than this says nothing: asked every `ASK_MS`, one this old means the page slept since. */
const FRESH_MS = ASK_MS + ANSWER_MS + 3_000;

/** What the desktop said about its own surfaces; `unknown` until it answered, and again after the page slept. */
export type DesktopUse = "free" | "used" | "unknown";

/**
 * Follow whether the desktop's own surfaces are in use (its built-in browser, a text typed in a native window). It is
 * asked only while `wanted`: when nothing but its answer holds a restart. macOS lets a hidden page sleep for minutes
 * and run for seconds, so an answer counts from when it was asked for, and one from before a sleep never does.
 */
export function followDesktopUse(wanted: () => boolean): {
  use: () => DesktopUse;
  /** Ask now if an answer is due: a page that just woke has only seconds until it sleeps again. */
  look: () => void;
  stop: () => void;
} {
  const ask = question();
  if (!ask) return { use: () => "free", look: () => {}, stop: () => {} };
  let current = 0;
  let askedAt: number | null = null;
  let said: { used: boolean; at: number } | null = null;
  const look = () => {
    const now = Date.now();
    if (!wanted()) {
      current++; // an answer still on its way is old by the time one is wanted again
      askedAt = null;
      said = null;
      return;
    }
    if (askedAt !== null && now - askedAt < ASK_MS) return;
    askedAt = now;
    const mine = ++current;
    const answer = (used: boolean) => {
      if (mine === current) said = { used, at: now };
    };
    const late = window.setTimeout(() => answer(true), ANSWER_MS);
    ask()
      .then((used) => answer(used !== false))
      .catch(() => answer(true))
      .finally(() => window.clearTimeout(late));
  };
  look();
  const timer = window.setInterval(look, 1_000);
  return {
    use: () => {
      const age = said ? Date.now() - said.at : Number.POSITIVE_INFINITY;
      if (!said || age < 0 || age > FRESH_MS) return "unknown";
      return said.used ? "used" : "free";
    },
    look,
    stop: () => {
      current++;
      window.clearInterval(timer);
    },
  };
}
