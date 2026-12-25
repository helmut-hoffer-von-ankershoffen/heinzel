// The splash's controller (ADR 0046). index.html paints the splash before React loads (#splash); from here on this
// drives it: asks hz until it answers, follows the machine's phase with one line, fades it out when the app is ready,
// shows the fix when hz doesn't answer, and brings it back over the app when hz goes away or restarts.
import { useQueryClient } from "@tanstack/react-query";
import { Check, Copy } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { api } from "@/api/client";
import { systemName } from "@/api/device";
import { usePlayful } from "@/api/queries";
import { token } from "@/api/token";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { Button } from "@/components/ui/button";
import { CodeInput } from "@/components/ui/code-input";
import { type MessageKey, shownVersion, t } from "@/i18n";
import { Branding } from "@/layout/Branding";
import { useDark, useSelectedTheme } from "@/layout/ThemeTokens";
import { nativeWorkspaces } from "@/layout/titlebar";
import { logEvent } from "@/lib/events";
import { installState } from "@/pwa/install";
import {
  fadeMs,
  GIVE_UP_MS,
  leaveAt,
  type Phase,
  type Problem,
  polling,
  retryDelay,
  type SplashState,
  visible,
  waiting,
} from "./machine";
import { readSnapshot, remember } from "./snapshot";
import { type SplashStore, splash, unreachableError } from "./store";

const LINES: Record<Exclude<Phase, "error">, MessageKey> = {
  starting: "splash.starting",
  connecting: "splash.connecting",
  "signing-in": "splash.signingIn",
  restarting: "splash.restarting",
  reconnecting: "splash.reconnecting",
  ready: "splash.ready",
};

/** `slow`: the question ran out of time instead of failing, as on a busy machine (or a dead connection). */
export type ProbeResult = { kind: "ok"; info: unknown } | { kind: "refused" } | { kind: "unreachable"; slow?: true };

/** How long one question to hz may take. A phone on a VPN can hold a request on a dead connection without ever
 * failing it: the splash then waited on that one request and said "Connecting" for good. A question that takes longer
 * is given up, and the next one opens a new connection. */
export const PROBE_TIMEOUT_MS = 5_000;
/** The longest one question may take once earlier ones ran out of time. */
export const PROBE_TIMEOUT_MAX_MS = 20_000;

/** How long hz on this computer may be too busy to answer before the page says what a person can do about it. */
export const BUSY_HELP_MS = 60_000;

/** A busy machine (a status read of 10 s and more) answers after the first 5 s: each question that ran out of time
 * is followed by one that waits twice as long, up to PROBE_TIMEOUT_MAX_MS, so the answer is not thrown away. */
export function probeTimeout(timeouts: number): number {
  return Math.min(PROBE_TIMEOUT_MAX_MS, PROBE_TIMEOUT_MS * 2 ** Math.max(0, timeouts));
}

/**
 * Ask hz whether it is there and knows this token: answered, refused, or not there. `/lifecycle` says both and its
 * version from memory; `/system/info` reads the installation first, and the splash waited half a second for that.
 */
export async function probeServer(timeoutMs = PROBE_TIMEOUT_MS): Promise<ProbeResult> {
  const started = performance.now();
  const fields = { operation: "web.splash", step: "probe" };
  const done = (result: ProbeResult, reason?: string, error?: unknown): ProbeResult => {
    logEvent(
      "web.splash.probe",
      {
        ...fields,
        phase: "end",
        outcome: result.kind === "ok" ? "ok" : "error",
        duration_ms: Math.round(performance.now() - started),
        reason: reason ?? (result.kind === "ok" ? undefined : result.kind),
        // A DOMException (an abort) is not an Error in every engine: its name is what tells the kind.
        error_type:
          typeof (error as { name?: unknown })?.name === "string" ? (error as { name: string }).name : undefined,
      },
      result.kind === "ok" ? "info" : "warn",
    );
    return result;
  };
  logEvent("web.splash.probe", { ...fields, phase: "start" }, "debug");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const sent = token();
    const { data, response } = await api.GET("/lifecycle", { signal: controller.signal, cache: "no-store" });
    // The session token of an `hz ui` that has since restarted: the client dropped it for this browser's device token
    // (dropRefusedDevice), so ask again with that before telling a paired window to sign in. Once only: a refused
    // device token is dropped too, and nothing is left to ask with.
    if (response.status === 401) {
      if (token() && token() !== sent) {
        clearTimeout(timer);
        done({ kind: "refused" }, "session-token-replaced");
        return probeServer(timeoutMs);
      }
      return done({ kind: "refused" });
    }
    // A proxy's gateway error: the hz behind it (`make web-dev`) is stopped. Any other status is hz answering, a 500
    // too: the screens say what it means.
    if (unreachableError({ status: response.status })) return done({ kind: "unreachable" }, "gateway");
    return done({ kind: "ok", info: response.ok ? data : undefined });
  } catch (error) {
    if (controller.signal.aborted) return done({ kind: "unreachable", slow: true }, "timeout", error);
    return done({ kind: "unreachable" }, "network", error);
  } finally {
    clearTimeout(timer);
  }
}

let early: Promise<ProbeResult> | null = null;

/** Send the first question before the app is drawn: its screens ask some 25 at once then, and hz answers in turn. */
export function askEarly(): void {
  early = probeServer();
}

/** The answer to the early question once, then a question of its own each time. */
function nextProbe(timeoutMs?: number): Promise<ProbeResult> {
  const sent = early;
  early = null;
  return sent ?? probeServer(timeoutMs);
}

/** The command that fixes it, to copy: no "run in the terminal" here, the terminal needs the hz that isn't there. */
function Command({ command }: { command: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // No clipboard: the command is on screen to type.
    }
  };
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-border bg-muted py-0.5 pr-0.5 pl-2">
      <code className="font-mono text-xs text-foreground">{command}</code>
      <Button
        variant="ghost"
        size="sm"
        className="h-6 px-1.5"
        onClick={copy}
        aria-label={t("copy.aria", { command })}
        title={copied ? t("copy.done") : t("copy.label")}
      >
        {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
        <span className="sr-only" aria-live="polite">
          {copied ? t("copy.done") : ""}
        </span>
      </Button>
    </span>
  );
}

/** What starts the server this page talks to: `hz ui serve`, or `make web-dev` while developing the app. */
export const START = import.meta.env.DEV ? "make web-dev" : "hz ui serve";
/** Gives a new link: for the installed web service at once, else by starting Heinzel. */
const NEW_LINK = START === "hz ui serve" ? "hz ui open" : START;

/**
 * The link `hz ui` printed, pasted: an installed app has no address bar to open it in. Only this page's own address
 * signs in (the token goes nowhere else); the page then reloads with it, as a `#token=…` link would.
 */
export function signInFromLink(
  value: string,
  here: Location = window.location,
): { ok: true; hash: string } | { ok: false; reason: "invalid" | "elsewhere" } {
  let link: URL;
  try {
    link = new URL(value.trim());
  } catch {
    return { ok: false, reason: "invalid" };
  }
  const token = new URLSearchParams(link.hash.replace(/^#/, "")).get("token");
  if (!token) return { ok: false, reason: "invalid" };
  if (link.origin !== here.origin) return { ok: false, reason: "elsewhere" };
  return { ok: true, hash: `#token=${encodeURIComponent(token)}` };
}

function PasteLink({ remote }: { remote: boolean }) {
  const [value, setValue] = useState("");
  const [reason, setReason] = useState<"invalid" | "elsewhere" | null>(null);
  return (
    <form
      className="flex w-full flex-col gap-2 text-left"
      onSubmit={(event) => {
        event.preventDefault();
        const result = signInFromLink(value);
        if (result.ok) {
          // The app's own hashchange handler adopts the token and reloads.
          window.location.hash = result.hash;
          return;
        }
        setReason(result.reason);
      }}
    >
      <label htmlFor="splash-paste" className="text-xs text-muted-foreground">
        {t(remote ? "splash.remotePasteLabel" : "splash.pasteLabel")}
      </label>
      <div className="flex gap-2">
        <CodeInput
          id="splash-paste"
          value={value}
          onChange={(event) => setValue(event.target.value)}
          placeholder={remote ? undefined : "http://127.0.0.1:…/#token=…"}
          type={remote ? "password" : "text"}
          className={remote ? "h-11 min-w-0 text-base" : undefined}
          autoCapitalize="none"
          autoCorrect="off"
          aria-describedby={reason ? "splash-paste-problem" : undefined}
        />
        <Button type="submit" size="sm" className={remote ? "h-11" : undefined} disabled={!value.trim()}>
          {t(remote ? "splash.signIn" : "splash.tokenTitle")}
        </Button>
      </div>
      {reason && (
        <p id="splash-paste-problem" role="alert" className="text-xs text-bad">
          {t(remote ? "splash.remotePasteProblem" : "splash.pasteProblem", {
            address: window.location.origin,
          })}
        </p>
      )}
    </form>
  );
}

export const isRemoteWorkspace = () =>
  (window as Window & { heinzelDesktop?: { remoteWorkspace?: boolean } }).heinzelDesktop?.remoteWorkspace === true;

export function RemoteWorkspaceSignIn() {
  return (
    <>
      <h1 className="text-lg font-semibold text-foreground">{t("splash.remoteTitle")}</h1>
      <p className="text-muted-foreground">{t("splash.remoteToken")}</p>
      <PasteLink remote />
    </>
  );
}

/** The fix for a problem: what happened, what to do, and the command that does it. */
export function isLocalLoopback(hostname: string): boolean {
  return ["localhost", "127.0.0.1", "[::1]", "::1"].includes(hostname.toLowerCase());
}

/** The server on this computer took the question and has no time to answer: it runs, so there is nothing to start. */
function Busy({ long }: { long: boolean }) {
  const computer = t(systemName() === "macOS" ? "splash.thisMac" : "splash.thisComputer");
  const title = t("splash.busyTitle", { computer });
  return (
    <>
      <h1 className="text-lg font-semibold text-foreground">{title.charAt(0).toUpperCase() + title.slice(1)}</h1>
      <p className="text-muted-foreground">{t("splash.busy")}</p>
      {long && <p className="text-muted-foreground">{t("splash.busyHelp", { computer })}</p>}
    </>
  );
}

function Fix({
  problem,
  offline,
  slow,
  long,
  checking,
  seconds,
  retry,
  hostname,
}: {
  problem: Problem;
  offline: boolean;
  slow: boolean;
  long: boolean;
  checking: boolean;
  seconds: number | null;
  retry: () => void;
  hostname: string;
}) {
  const local = isLocalLoopback(hostname) && !isRemoteWorkspace();
  if (problem === "unreachable")
    return (
      <div role="alert" className="flex max-w-md flex-col items-center gap-3 text-sm">
        <SleepingUnderTree />
        {slow && local ? (
          <Busy long={long} />
        ) : (
          <>
            <h1 className="text-lg font-semibold text-foreground">
              {slow && !offline ? "Waiting for an answer" : "Connection unavailable"}
            </h1>
            <p className="text-muted-foreground">
              {offline
                ? "Your browser reports that this device is offline."
                : slow
                  ? "The server has not answered in time. It may be busy; this page keeps trying."
                  : "This page could not reach its server."}
            </p>
            <p className="text-muted-foreground">
              {local
                ? "Check the connection on this computer. If needed, start the web server in a terminal:"
                : "Check this device's connection and your remote network or Tailscale connection."}
            </p>
            {local && <Command command={START} />}
          </>
        )}
        <p role="status" className="text-xs text-muted-foreground">
          {checking ? "Checking connection…" : seconds !== null ? `Next try in ${seconds}s` : "Waiting to retry…"}
        </p>
        <Button type="button" size="sm" onClick={retry} disabled={checking}>
          Try now
        </Button>
      </div>
    );

  const remote = isRemoteWorkspace();
  if (remote && problem === "token") {
    return (
      <div role="alert" className="flex w-full max-w-md flex-col items-center gap-3 text-sm">
        <RemoteWorkspaceSignIn />
      </div>
    );
  }
  const installed = installState() === "installed";
  const [title, text, lead] = [
    "splash.tokenTitle",
    installed ? "splash.tokenApp" : "splash.token",
    "splash.tokenCommand",
  ] as const;
  return (
    <div role="alert" className="flex max-w-md flex-col items-center gap-3 text-sm">
      <h1 className="text-lg font-semibold text-foreground">{t(title)}</h1>
      <p className="text-muted-foreground">{t(text, installed ? { command: START } : {})}</p>
      {!remote && (
        <>
          <p className="text-muted-foreground">{t(lead, { command: START })}</p>
          <Command command={NEW_LINK} />
        </>
      )}
      <PasteLink remote={false} />
    </div>
  );
}

/** The server is taking a nap; keep the existing recovery steps visible below the illustration. */
function SleepingUnderTree() {
  const playful = usePlayful();
  if (!playful) return null;
  return (
    <div aria-hidden="true" data-testid="offline-scene" className="relative flex h-24 w-44 items-end justify-center">
      <svg
        aria-hidden="true"
        viewBox="0 0 176 96"
        className="absolute inset-0 size-full text-emerald-700/70 dark:text-emerald-300/70"
      >
        <path
          d="M83 8 63 32h10L55 52h13L46 75h74L98 52h13L93 32h10L83 8Z"
          fill="currentColor"
          stroke="currentColor"
          strokeWidth="5"
          strokeLinecap="round"
        />
        <path
          d="M83 84c-18-8-39-5-54 2m54-2c23-8 46-4 64 2"
          fill="none"
          stroke="currentColor"
          strokeWidth="3"
          strokeLinecap="round"
        />
        <path d="M83 74v14M66 86h48" stroke="currentColor" strokeWidth="4" strokeLinecap="round" />
      </svg>
      <HeinzelAvatar state="asleep" age="young" shirt="teal" className="relative z-10 h-[4.5rem] w-11" />
    </div>
  );
}

/** A tiny search scene shown while the splash checks whether hz has returned. */
function SearchingScene() {
  const playful = usePlayful();
  if (!playful) return null;
  return (
    <div
      aria-hidden="true"
      data-testid="connection-scene"
      className="relative flex h-20 w-20 items-center justify-center"
    >
      <HeinzelAvatar state="thinking" age="young" shirt="teal" className="h-16 w-10" />
      <svg
        aria-hidden="true"
        viewBox="0 0 40 40"
        className="splash-search-glass absolute right-0 top-3 size-8 text-primary"
      >
        <circle cx="16" cy="16" r="10" fill="none" stroke="currentColor" strokeWidth="3" />
        <path d="m23 23 11 11" stroke="currentColor" strokeWidth="4" strokeLinecap="round" />
      </svg>
    </div>
  );
}

/** The line for a phase; "Signing you in…" only while the token is checked or this browser pairs. */
function line(state: SplashState): string {
  if (state.phase === "error") return "";
  if (state.phase === "signing-in" && state.authorized && !state.pairing) return t("splash.opening");
  return t(LINES[state.phase]);
}

const byId = (id: string) => document.getElementById(id);
/** How long a suspected outage waits before hz is asked a second time. */
const CONFIRM_MS = 500;

/** Show #splash over the app while `shown` (the app can't take focus meanwhile); fade it out, never too early. */
function useSplashElement(state: SplashState, now: () => number) {
  const shown = visible(state);
  const { since } = state;
  // Where focus was when the splash came over the app (`inert` drops it), so it goes back there.
  const focused = useRef<HTMLElement | null>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `since` is read through `state`, the latest one
  useEffect(() => {
    const element = byId("splash");
    const app = byId("root");
    if (!element) return;
    if (shown) {
      element.hidden = false;
      const active = document.activeElement;
      if (active instanceof HTMLElement && active !== document.body && app?.contains(active)) focused.current = active;
      app?.setAttribute("inert", "");
      const frame = requestAnimationFrame(() => element.removeAttribute("data-leaving"));
      return () => cancelAnimationFrame(frame);
    }
    let fade: ReturnType<typeof setTimeout> | undefined;
    const leave = setTimeout(() => {
      element.setAttribute("data-leaving", "");
      app?.removeAttribute("inert");
      if (focused.current?.isConnected) focused.current.focus({ preventScroll: true });
      focused.current = null;
      fade = setTimeout(() => {
        element.hidden = true;
      }, fadeMs());
    }, leaveAt(state, now()) - now());
    return () => {
      clearTimeout(leave);
      clearTimeout(fade);
    };
  }, [shown, since, now]);
  // The line, and whether the CSS shows the progress or the fix.
  useEffect(() => {
    const element = byId("splash");
    const text = byId("splash-line");
    if (element) element.dataset.state = state.phase === "error" ? "error" : "busy";
    if (text) text.textContent = line(state);
  }, [state]);
}

type Props = {
  store?: SplashStore;
  probe?: (timeoutMs?: number) => Promise<ProbeResult>;
  now?: () => number;
  reload?: () => void;
  hostname?: string;
};
/** The version the last start remembered is not hz's until hz says so: a phone that cannot reach it must not show an
 * old build's number as if it were the one it is connecting to. */
function forgetShownVersion() {
  const shown = byId("splash-version");
  if (shown) shown.textContent = "";
}

const reloadPage = () => window.location.reload();
const clock = () => performance.now();

export function Splash({
  store = splash,
  probe = nextProbe,
  now = clock,
  reload = reloadPage,
  hostname = window.location.hostname,
}: Props) {
  const state = useSyncExternalStore(store.subscribe, store.get);
  const client = useQueryClient();
  const theme = useSelectedTheme();
  const dark = useDark();
  const connecting = state.phase === "connecting" || state.phase === "reconnecting";
  useSplashElement(state, now);
  const asking = polling(state);
  const waits = waiting(state);
  const [offline, setOffline] = useState(() => navigator.onLine === false);
  const [slow, setSlow] = useState(false);
  /** It has been slow for BUSY_HELP_MS without an answer in between. */
  const [long, setLong] = useState(false);
  const [checking, setChecking] = useState(false);
  const [seconds, setSeconds] = useState<number | null>(null);
  const retryNow = useRef<() => void>(() => undefined);

  useEffect(() => store.send({ type: "mounted" }), [store]);
  useEffect(() => {
    setLong(false);
    if (!slow) return;
    const timer = setTimeout(() => setLong(true), BUSY_HELP_MS);
    return () => clearTimeout(timer);
  }, [slow]);

  /** The hz that answered this page last: a quick restart replaces it without a single question failing. */
  const answering = useRef<unknown>(undefined);
  /** Tell the machine what hz answered; whether to ask again. */
  const apply = useCallback(
    (answer: ProbeResult): boolean => {
      setSlow(answer.kind === "unreachable" && answer.slow === true);
      if (answer.kind === "ok") {
        // hz answers after it didn't (before the app booted, too): every screen reads again, where the person was.
        const back = store.get().lost;
        const { instance, version } = (answer.info ?? {}) as { instance?: unknown; version?: unknown };
        // hz came back as another version: this page's files are the old ones, so load the new app.
        const known = readSnapshot().version;
        if (
          back &&
          typeof version === "string" &&
          known &&
          known !== version &&
          !(store.get().booted && nativeWorkspaces())
        ) {
          remember({ version });
          reload();
          return false;
        }
        if (typeof version === "string") {
          remember({ version });
          const element = byId("splash-version");
          if (element) element.textContent = `v${shownVersion(version)}`;
        }
        const before = answering.current;
        answering.current = instance ?? version ?? before;
        store.send({ type: "answered" });
        if (back || (before !== undefined && before !== answering.current)) void client.invalidateQueries();
        return false;
      }
      // The host says so itself when hz is gone from an open workspace: no picture over it.
      if (store.get().phase === "ready" && nativeWorkspaces()) return false;
      if (answer.kind === "refused") {
        store.send({ type: "refused" });
        return false;
      }
      if (!store.get().booted) forgetShownVersion();
      store.send({ type: "unreachable", at: now() });
      return polling(store.get());
    },
    [store, client, now, reload],
  );

  // Answers apply in the order the questions went out: a late "not there" never undoes a newer answer.
  const asked = useRef(0);
  const applied = useRef(0);
  const inFlight = useRef<Promise<boolean> | null>(null);
  /** Questions in a row that ran out of time: the next one waits longer. */
  const timeouts = useRef(0);
  /** Ask hz once and tell the machine; whether to ask again. `confirm` asks twice before calling hz gone. */
  const ask = useCallback(
    (confirm = false): Promise<boolean> => {
      if (inFlight.current) return inFlight.current;
      const request = (async () => {
        setChecking(true);
        setSeconds(null);
        const number = ++asked.current;
        const question = async () => {
          const result = await probe(probeTimeout(timeouts.current));
          timeouts.current = result.kind === "unreachable" && result.slow ? timeouts.current + 1 : 0;
          return result;
        };
        let answer = await question();
        if (confirm && answer.kind === "unreachable") {
          await new Promise((resolve) => setTimeout(resolve, CONFIRM_MS));
          answer = await question();
        }
        if (number < applied.current) return false;
        applied.current = number;
        return apply(answer);
      })().finally(() => {
        inFlight.current = null;
        setChecking(false);
      });
      inFlight.current = request;
      return request;
    },
    [probe, apply],
  );

  // Until hz answered and let this page in, or until it is back: ask every POLL_MS.
  useEffect(() => {
    if (!asking) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let ticker: ReturnType<typeof setInterval> | undefined;
    let running = false;
    let misses = 0;
    const clear = () => {
      clearTimeout(timer);
      clearInterval(ticker);
    };
    const loop = async () => {
      if (stopped || running) return;
      clear();
      running = true;
      if (await ask()) {
        if (!stopped) {
          const delay = retryDelay(++misses);
          const due = Date.now() + delay;
          const update = () => setSeconds(Math.max(0, Math.ceil((due - Date.now()) / 1000)));
          update();
          ticker = setInterval(update, 250);
          timer = setTimeout(loop, delay);
        }
      }
      running = false;
    };
    retryNow.current = () => {
      if (!running) void loop();
    };
    void loop();
    return () => {
      stopped = true;
      clear();
      retryNow.current = () => undefined;
    };
  }, [asking, ask]);

  useEffect(() => {
    const update = () => {
      setOffline(navigator.onLine === false);
      if (navigator.onLine !== false) retryNow.current();
    };
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);

  // Something suspects hz went away (a call couldn't reach it) or was replaced: ask once; the loop above takes over if
  // it is gone.
  const handled = useRef(0);
  useEffect(() => {
    if (state.checks === handled.current) return;
    handled.current = state.checks;
    // The host monitors an established workspace and owns its Pause/Resume controls: only which hz it is, is asked here.
    if (state.booted && !state.reopened && nativeWorkspaces()) return;
    if (!asking) void ask(true); // a blip (a laptop waking up) doesn't bring the overlay back
  }, [state.checks, state.booted, state.reopened, asking, ask]);

  // Give up after GIVE_UP_MS of waiting: the fix instead of a spinner forever.
  useEffect(() => {
    if (!waits || !state.asked) return; // a page that took long to load hasn't waited for hz yet
    const timer = setTimeout(() => store.send({ type: "timeout" }), Math.max(0, state.since + GIVE_UP_MS - now()));
    return () => clearTimeout(timer);
  }, [waits, state.since, state.asked, store, now]);

  // A theme's logo once the list arrived, drawn by the sidebar's component; the built-in theme keeps index.html's
  // brand, which shows the app's icon file (/favicon.svg), so the splash doesn't switch artwork while it is up.
  const [brand, setBrand] = useState<HTMLElement | null>(null);
  useLayoutEffect(() => {
    if (!theme?.logo || theme.name === "default" || brand) return;
    const element = byId("splash-brand");
    element?.replaceChildren();
    setBrand(element);
  }, [theme, brand]);
  const problem = byId("splash-problem");

  return (
    <>
      {brand && createPortal(<Branding theme={theme} dark={dark} />, brand)}
      {problem &&
        state.phase === "error" &&
        state.problem &&
        createPortal(
          <Fix
            problem={state.problem}
            offline={offline}
            slow={slow}
            long={long}
            checking={checking}
            seconds={seconds}
            retry={() => retryNow.current()}
            hostname={hostname}
          />,
          problem,
        )}
      {connecting && byId("splash-art") && createPortal(<SearchingScene />, byId("splash-art") as HTMLElement)}
    </>
  );
}

/** Without a token there's nothing to wait for: the page says how to get one, so the splash goes at once. */
export function SplashGone({ store = splash, now = clock }: Pick<Props, "store" | "now">) {
  const state = useSyncExternalStore(store.subscribe, store.get);
  useSplashElement(state, now);
  useEffect(() => {
    store.send({ type: "answered" });
    store.send({ type: "themed" });
  }, [store]);
  return null;
}
