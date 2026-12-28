// A short, local-only cue for genuinely new notices; independent of the background soundscape.
const PREFERENCE = "hz.notification-sound";
const PLAYED = "hz.notification-sound.played";
const MAX_PLAYED = 200;
const WAKE_MS = 1000;

let context: AudioContext | null = null;
/** Audio ran once after a gesture, so it may be resumed without another one. */
let unlocked = false;
let playing = 0;
const seenThisTab = new Set<string>();

function audioContextConstructor(): typeof AudioContext | undefined {
  return typeof window !== "undefined" ? window.AudioContext : undefined;
}

function readPlayed(): string[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(PLAYED) ?? "[]");
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
  } catch {
    return [];
  }
}

function writePlayed(ids: string[]): void {
  try {
    localStorage.setItem(PLAYED, JSON.stringify(ids.slice(-MAX_PLAYED)));
  } catch {
    // Private browsing or a full storage quota must not break notifications.
  }
}

export function notificationSoundAvailable(): boolean {
  return audioContextConstructor() !== undefined;
}

export function notificationSoundEnabled(): boolean {
  try {
    return localStorage.getItem(PREFERENCE) === "on";
  } catch {
    return false;
  }
}

/** Resume audio only in response to a deliberate user gesture; the caller may persist ON after this succeeds. */
export async function primeNotificationSound(): Promise<boolean> {
  const AudioContextConstructor = audioContextConstructor();
  if (!AudioContextConstructor) return false;
  try {
    context ??= new AudioContextConstructor();
    if (context.state !== "running") await context.resume();
    unlocked ||= context.state === "running";
    return context.state === "running";
  } catch {
    return false;
  }
}

/** Audio rests while nothing may play it: a context that runs all day keeps the computer awake. */
async function rest(): Promise<void> {
  if (!notificationSoundEnabled() && playing === 0 && context?.state === "running")
    await context.suspend().catch(() => undefined);
}

/** On the first gesture, also with the preference off: a notice somebody asked a sound for may come later. */
export async function unlockNotificationSound(): Promise<boolean> {
  const ready = await primeNotificationSound();
  await rest();
  return ready;
}

export async function setNotificationSoundEnabled(enabled: boolean): Promise<boolean> {
  if (enabled && !(await primeNotificationSound())) return false;
  try {
    localStorage.setItem(PREFERENCE, enabled ? "on" : "off");
    return true;
  } catch {
    return false;
  }
}

function playDing(): boolean {
  if (context?.state !== "running") return false;
  try {
    const now = context.currentTime;
    const oscillator = context.createOscillator();
    const gain = context.createGain();
    oscillator.type = "sine";
    oscillator.frequency.setValueAtTime(880, now);
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.exponentialRampToValueAtTime(0.12, now + 0.018);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.24);
    playing += 1;
    oscillator.onended = () => {
      playing -= 1;
      void rest();
    };
    oscillator.connect(gain);
    gain.connect(context.destination);
    oscillator.start(now);
    oscillator.stop(now + 0.25);
    return true;
  } catch {
    return false;
  }
}

async function claimNotice(id: string): Promise<boolean> {
  const claim = () => {
    const played = readPlayed();
    if (played.includes(id)) return false;
    played.push(id);
    writePlayed(played);
    return true;
  };
  // Web Locks serialize simultaneous events from open tabs. Older browsers still get a persistent seen list.
  if (navigator.locks) {
    return navigator.locks.request(`hz-notification-sound:${id}`, { mode: "exclusive" }, claim);
  }
  return claim();
}

/** The page's audio, ready again after a rest; a browser that never answers must not hold the notice. */
async function wake(): Promise<void> {
  if (!unlocked) return;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise((done) => {
    timer = setTimeout(done, WAKE_MS);
  });
  await Promise.race([primeNotificationSound(), late]);
  clearTimeout(timer);
}

/**
 * A list refresh is not a new notice; call only for the stream's `notice` event. `asked`: this one with a sound. True:
 * this page made it. "app": the app around the page (`inApp`) has to, as nobody sees the page or it may not play yet.
 */
export async function dingForNotice(
  id: string,
  expires?: string | null,
  asked = false,
  inApp = false,
): Promise<boolean | "app"> {
  if (seenThisTab.has(id)) return false;
  seenThisTab.add(id);
  const may = () => (asked || notificationSoundEnabled()) && document.visibilityState === "visible";
  const app = asked && inApp;
  if (!may() && !app) return false;
  try {
    if (!(await claimNotice(id))) return false; // another window makes it, or its app
    if (may()) await wake();
  } catch {
    return false;
  }
  // A queued Web Lock or suspended tab may resume after this meeting's boundary.
  if (expires && !(Date.now() < Date.parse(expires))) return false;
  // The ID stays consumed also when browser autoplay policy suspended audio: reconnects must never replay an old notice.
  return (may() && playDing()) || (app && "app");
}

/** The stream's changed event refreshes history; only its due notice event can produce a sound. */
export function dingForStreamEvent(
  event:
    | { event: "changed"; latest: string | null }
    | { event: "notice"; notice: { id: string; expires?: string | null; with_sound?: boolean } },
  inApp = false,
): Promise<boolean | "app"> {
  if (event.event !== "notice") return Promise.resolve(false);
  const { id, expires, with_sound: asked } = event.notice;
  return dingForNotice(id, expires, asked === true, inApp);
}
