// Where this device is, told to the workspace this page belongs to (ADR 0251). In the Heinzel app the app answers and
// guards the yes; only a real browser is asked itself, so there are never two questions. The system's own question
// comes after a press alone; everything else takes what is allowed already, or nothing.
import { token } from "@/api/token";
import { appPlace, deviceHeaders, gaveOne, inAnApp, switchedOff, tellTheApp } from "./device";

export const FRESH_MS = 30 * 60_000;
/** An answer waits no longer for the place: what comes later counts from the next question on. */
export const WAITS_MS = 2_000;
const MEASURE_MS = 15_000;
const MINE = "/api/_web/place/mine";

export type Word = "given" | "denied" | "off" | "insecure" | "unknown";
export type Where = {
  word: Word;
  place?: { latitude: number; longitude: number; accuracy: number; at: string };
  /** The person said in the app that this workspace is not their own: for their own questions alone. */
  guest?: boolean;
};
const WORDS: ReadonlySet<unknown> = new Set(["given", "denied", "off", "insecure", "unknown"]);
const rounded = (degrees: number) => Math.round(degrees * 100) / 100;

/** What an app or a browser said, taken apart; null for “not asked yet” and for what is no answer. */
export function whereOf(said: unknown): Where | null {
  if (typeof said !== "object" || said === null || !("word" in said) || !WORDS.has(said.word)) return null;
  const word = said.word as Word;
  if (word !== "given") return { word };
  const place = "place" in said ? (said.place as Record<string, unknown> | null) : null;
  const { latitude, longitude, accuracy, at } = place ?? {};
  if (typeof latitude !== "number" || typeof longitude !== "number" || typeof at !== "string") return null;
  return {
    word,
    place: {
      latitude: rounded(latitude),
      longitude: rounded(longitude),
      accuracy: Math.max(1000, typeof accuracy === "number" ? accuracy : 1000),
      at,
    },
    ...("guest" in said && said.guest === true ? { guest: true } : {}),
  };
}

async function fromTheBrowser(ask: boolean): Promise<Where | null> {
  if (!window.isSecureContext) return { word: "insecure" };
  if (!navigator.geolocation) return { word: "unknown" };
  if (!ask) {
    // A browser that can't say whether it would ask counts as one that would.
    const state = await navigator.permissions?.query({ name: "geolocation" }).then(
      (permission) => permission.state,
      () => "prompt",
    );
    if (state === "denied") return { word: "denied" };
    if (state !== "granted") return null;
  }
  return new Promise((resolve) => {
    navigator.geolocation.getCurrentPosition(
      ({ coords, timestamp }) =>
        resolve(
          whereOf({
            word: "given",
            place: {
              latitude: coords.latitude,
              longitude: coords.longitude,
              accuracy: coords.accuracy,
              at: new Date(timestamp).toISOString(),
            },
          }),
        ),
      (error) => resolve({ word: error.code === error.PERMISSION_DENIED ? "denied" : "unknown" }),
      { enableHighAccuracy: false, maximumAge: 10 * 60_000, timeout: MEASURE_MS },
    );
  });
}

async function measure(ask: boolean): Promise<Where | null> {
  const app = appPlace();
  if (app?.now) return whereOf(await app.now(ask));
  return inAnApp() ? null : fromTheBrowser(ask); // an app from before this says nothing, and nobody else asks for it
}

let toldAt = Number.NEGATIVE_INFINITY;
let telling: Promise<Word | null> | null = null;
/** Set once the server has said that it knows no places: an older hz is never asked again. */
let nobodyListens = false;

/** For tests, and for a page that has signed out. */
export function startAgain(): void {
  toldAt = Number.NEGATIVE_INFINITY;
  telling = null;
  nobodyListens = false;
}

async function tell(ask: boolean, after?: Promise<unknown>): Promise<Word | null> {
  const where = await measure(ask); // at once: a system and the app take only a press of just now
  await after;
  if (where === null || !token()) return null;
  // Where nobody was asked, hz hears nothing at all; a no is news only to one that has a place.
  if (where.word !== "given" && !ask && !gaveOne.get()) return where.word;
  const answer = await globalThis.fetch(
    new Request(`${window.location.origin}${MINE}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token()}`, ...deviceHeaders() },
      body: JSON.stringify(ask ? { ...where, pressed: true } : where),
      signal: AbortSignal.timeout(10_000),
    }),
  );
  if (answer.status === 404) nobodyListens = true;
  if (!answer.ok) return null;
  const { know } = (await answer.json().catch(() => ({}))) as { know?: boolean };
  const kept = where.word === "given" && know !== false;
  if (know === false) switchedOff.set(true); // off or forgotten, here or from another device: a press brings it back
  if (kept) toldAt = Date.now();
  if (where.word !== "unknown") gaveOne.set(kept); // hz then still has the place before
  if (ask) tellTheApp(); // the press counts for the workspace's place too, where this app says that one
  window.dispatchEvent(new Event("hz:place-told"));
  return where.word;
}

/** Tell hz where this device is. `ask`: the person pressed for it, so the system may put its question, and what was
 *  forgotten comes back. `after`: hz hears it only then. */
export function tellWhere({
  ask = false,
  after,
}: {
  ask?: boolean;
  after?: Promise<unknown>;
} = {}): Promise<Word | null> {
  if (nobodyListens || (switchedOff.get() && !ask)) return Promise.resolve(null);
  if (telling && !ask) return telling;
  const now = tell(ask, after).catch(() => null);
  telling = now;
  void now.finally(() => {
    if (telling === now) telling = null;
  });
  return now;
}

/** Before a question goes out: a place older than half an hour is measured anew, for two seconds at most. */
export async function freshPlace(): Promise<void> {
  if (Date.now() - toldAt < FRESH_MS) return;
  await Promise.race([tellWhere(), new Promise((resolve) => setTimeout(resolve, WAITS_MS))]);
}

/** Tell it again when it may have changed: this page comes to the front, another network, or the app has moved. */
export function followWhere(): () => void {
  const again = () => void (document.visibilityState === "visible" && tellWhere());
  window.addEventListener("focus", again);
  window.addEventListener("online", again);
  window.addEventListener("heinzel-place-change", again);
  document.addEventListener("visibilitychange", again);
  again();
  return () => {
    window.removeEventListener("focus", again);
    window.removeEventListener("online", again);
    window.removeEventListener("heinzel-place-change", again);
    document.removeEventListener("visibilitychange", again);
  };
}
