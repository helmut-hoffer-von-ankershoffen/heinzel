import { readFileSync } from "node:fs";
import { join } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";
import { keepTheme } from "@/layout/keptTheme";
import { acmeTheme, config, shell, themeList } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { GIVE_UP_MS, initial, POLL_MAX_MS, reduce, type SplashEvent } from "./machine";
import {
  askEarly,
  BUSY_HELP_MS,
  isLocalLoopback,
  PROBE_TIMEOUT_MS,
  type ProbeResult,
  probeServer,
  probeTimeout,
  Splash,
  SplashGone,
  START,
  signInFromLink,
} from "./Splash";
import { createSplashStore, splash as pageSplash } from "./store";

const page = readFileSync(join(process.cwd(), "index.html"), "utf8"); // vitest runs in web/
const markup = /<div id="splash"[\s\S]*?<\/div>\s*(?=<script>)/.exec(page)?.[0] ?? "";
const ok: ProbeResult = { kind: "ok", info: { version: "0.9.1" } };
const gone: ProbeResult = { kind: "unreachable" };

let started = 0;
const now = () => Date.now() - started;
const splash = () => document.getElementById("splash") as HTMLElement;
const line = () => document.getElementById("splash-line")?.textContent;
const ready = () =>
  createSplashStore(
    ([{ type: "mounted" }, { type: "answered" }, { type: "themed" }] as SplashEvent[]).reduce(reduce, initial),
  );

function mount(
  probe: () => Promise<ProbeResult>,
  store = createSplashStore(),
  reload: () => void = () => undefined,
  hostname?: string,
) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const refresh = vi.spyOn(client, "invalidateQueries");
  render(
    <QueryClientProvider client={client}>
      <Splash store={store} probe={probe} now={now} reload={reload} hostname={hostname} />
    </QueryClientProvider>,
    { container: document.getElementById("root") as HTMLElement },
  );
  return { store, refresh };
}

const passes = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

beforeEach(() => {
  vi.useFakeTimers();
  started = Date.now();
  document.body.innerHTML = `${markup}<div id="root"></div>`;
  mockApi({ ...shell, "/api/system/theme/list": themeList("acme") });
});

afterEach(() => {
  vi.useRealTimers();
  document.body.innerHTML = "";
});

describe("the splash", () => {
  it("connects, opens, then fades out once the theme is on the page, never before its least time", async () => {
    const probe = vi.fn(async () => ok);
    const { store, refresh } = mount(probe);
    await passes(0);
    expect(line()).toBe("Opening…");
    expect(document.getElementById("root")).toHaveAttribute("inert");
    act(() => store.send({ type: "themed" }));
    await passes(250);
    expect(splash()).not.toHaveAttribute("data-leaving"); // 300 ms at least
    await passes(100);
    expect(splash()).toHaveAttribute("data-leaving");
    expect(document.getElementById("root")).not.toHaveAttribute("inert");
    await passes(250);
    expect(splash().hidden).toBe(true);
    expect(probe).toHaveBeenCalledTimes(1);
    expect(refresh).not.toHaveBeenCalled();
    expect(document.getElementById("splash-version")?.textContent).toBe("v0.9.1");
    expect(document.querySelector('#splash-brand img[src^="/theme-assets/"]')).toHaveAttribute(
      "alt",
      acmeTheme.logo?.alt,
    );
  });

  it("asks one light question before the app is drawn, and leaves on its answer whatever else is still on its way", async () => {
    keepTheme({ theme: { ...acmeTheme, selected: true }, signals: {} });
    sessionStorage.setItem("hz.token", "test-token");
    const never = new Promise<never>(() => {});
    const { calls } = mockApi(
      Object.fromEntries([
        ...Object.keys(shell).map((path) => [path, () => never]),
        ["/api/system/theme/list", () => never],
        ["/api/system/info", () => never],
        ["/api/lifecycle", { instance: "one", version: "0.9.1", restartable: true }],
      ]),
    );
    const paths = () => calls.map((call) => new URL(call.url).pathname);
    askEarly();
    await passes(0);
    expect(paths()).toEqual(["/api/lifecycle"]);
    render(<App hasToken />, { container: document.getElementById("root") as HTMLElement });
    await passes(400);
    expect(splash()).toHaveAttribute("data-leaving");
    expect(document.getElementById("splash-version")?.textContent).toBe("v0.9.1");
    expect(paths().filter((path) => path === "/api/lifecycle")).toHaveLength(1);
    expect(paths().length).toBeGreaterThan(5);
    localStorage.clear();
  });

  it("says that hz is not there although it knows the last theme", async () => {
    keepTheme({ theme: { ...acmeTheme, selected: true }, signals: {} });
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.reject(new TypeError("Failed to fetch"))),
    );
    sessionStorage.setItem("hz.token", "test-token");
    askEarly();
    render(<App hasToken />, { container: document.getElementById("root") as HTMLElement });
    await passes(0);
    expect(line()).toBe("Connecting to hz…");
    await passes(GIVE_UP_MS + 200);
    expect(splash()).not.toHaveAttribute("data-leaving");
    expect(screen.getByRole("alert")).toHaveTextContent("Connection unavailable");
    localStorage.clear();
  });

  it("signs you in while this browser pairs", async () => {
    const store = createSplashStore();
    store.send({ type: "pairing" });
    mount(
      vi.fn(async () => ok),
      store,
    );
    await passes(0);
    expect(line()).toBe("Signing you in…");
  });

  it("goes without a fade for someone who asked the system for less motion", async () => {
    vi.spyOn(window, "matchMedia").mockImplementation(
      (query: string) => ({ matches: query.includes("reduced-motion") }) as MediaQueryList,
    );
    const { store } = mount(vi.fn(async () => ok));
    act(() => store.send({ type: "themed" }));
    await passes(300);
    expect(splash()).toHaveAttribute("data-leaving");
    await passes(1); // not the 200 ms fade
    expect(splash().hidden).toBe(true);
  });

  it("keeps asking while hz doesn't answer, shows the fix, and the app reads everything again when hz starts", async () => {
    let answer: ProbeResult = gone;
    const probe = vi.fn(async (): Promise<ProbeResult> => answer);
    const { store, refresh } = mount(probe);
    await passes(0);
    expect(line()).toBe("Connecting to hz…");
    await passes(GIVE_UP_MS - 100);
    expect(screen.queryByRole("alert")).toBeNull();
    await passes(200);
    await passes(0); // playful preference query settles before inspecting its optional illustration
    expect(screen.getByRole("alert")).toHaveTextContent("Connection unavailable");
    expect(screen.getByTestId("offline-scene")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("This page could not reach its server");
    expect(screen.getByRole("alert")).toHaveTextContent(/Next try in \d+s/);
    expect(screen.getByRole("button", { name: `Copy the command ${START}` })).toBeInTheDocument();
    expect(splash().dataset.state).toBe("error");
    answer = ok;
    await passes(1_000);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(refresh).toHaveBeenCalled(); // what failed while hz was away reads again, booted or not
    expect(store.get().phase).toBe("ready"); // it waited long enough: the theme follows when its list is read again
    await passes(500);
    expect(splash().hidden).toBe(true);
  });

  it("says the Mac is busy, with nothing to do for a minute, when the questions run out of time", async () => {
    const agent = vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (Macintosh) Safari/605");
    let answer: ProbeResult = { kind: "unreachable", slow: true };
    const { store } = mount(vi.fn(async (): Promise<ProbeResult> => answer));
    await passes(GIVE_UP_MS + 100);
    const alert = () => screen.getByRole("alert");
    expect(alert()).toHaveTextContent("This Mac is very busy");
    expect(alert()).toHaveTextContent("It goes on by itself");
    expect(alert()).not.toHaveTextContent(/Connection unavailable|connection|terminal|close|restart/i);
    expect(screen.queryByText(START)).toBeNull(); // the server runs: a second one would only find its port taken
    await passes(BUSY_HELP_MS - GIVE_UP_MS - 200);
    expect(alert()).not.toHaveTextContent(/close/i);
    await passes(200);
    expect(alert()).toHaveTextContent("Close apps you do not need");
    expect(alert()).toHaveTextContent("restart this Mac");
    expect(screen.queryByText(START)).toBeNull();
    answer = gone; // the next question fails outright: now it is gone
    await passes(POLL_MAX_MS);
    expect(alert()).toHaveTextContent("Connection unavailable");
    expect(screen.getByRole("button", { name: `Copy the command ${START}` })).toBeInTheDocument();
    answer = { kind: "unreachable", slow: true }; // it is back, and busy again: the minute starts anew
    await passes(POLL_MAX_MS);
    expect(alert()).toHaveTextContent("This Mac is very busy");
    expect(alert()).not.toHaveTextContent(/close/i);
    answer = ok;
    await passes(POLL_MAX_MS);
    expect(store.get().phase).toBe("ready");
    agent.mockRestore();
  });

  it("calls it a computer where it is no Mac, and on another device asks for a look at the connection", async () => {
    const agent = vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (X11; Linux x86_64)");
    const slow = async (): Promise<ProbeResult> => ({ kind: "unreachable", slow: true });
    mount(slow);
    await passes(GIVE_UP_MS + 100);
    expect(screen.getByRole("alert")).toHaveTextContent("This computer is very busy");
    cleanup();
    document.body.innerHTML = `${markup}<div id="root"></div>`;
    mount(slow, createSplashStore(), () => undefined, "mini.tailnet.ts.net");
    await passes(GIVE_UP_MS + 100);
    // A dead connection runs out of time just the same, so the page does not claim to know which it is.
    expect(screen.getByRole("alert")).toHaveTextContent("Waiting for an answer");
    expect(screen.getByRole("alert")).toHaveTextContent("It may be busy");
    expect(screen.getByRole("alert")).toHaveTextContent("Tailscale");
    agent.mockRestore();
  });

  it("waits longer for each question after one ran out of time, and starts over once hz answers", async () => {
    const waited: (number | undefined)[] = [];
    let answer: ProbeResult = { kind: "unreachable", slow: true };
    mount(
      vi.fn(async (timeoutMs?: number): Promise<ProbeResult> => {
        waited.push(timeoutMs);
        return answer;
      }),
    );
    await passes(60_000);
    expect(waited.slice(0, 4)).toEqual([5_000, 10_000, 20_000, 20_000]);
    answer = ok;
    await passes(POLL_MAX_MS);
    expect(probeTimeout(0)).toBe(5_000);
  });

  it("hides splash illustrations when playful art is disabled and keeps recovery words", async () => {
    const quiet = {
      ...shell,
      "/api/system/config/show": {
        ...config,
        settings: [
          ...config.settings,
          {
            section: "hz",
            key: "playful",
            value: false,
            default: true,
            source: "user",
            env: "HZ_PLAYFUL",
            description: "",
          },
        ],
      },
    };
    mockApi(quiet);
    let answer: (result: ProbeResult) => void = () => undefined;
    mount(() => new Promise<ProbeResult>((resolve) => (answer = resolve)));
    await passes(0);
    expect(line()).toBe("Connecting to hz…");
    expect(screen.queryByTestId("connection-scene")).toBeNull();
    await act(async () => answer(gone));
    await passes(GIVE_UP_MS + 100);
    expect(screen.queryByTestId("offline-scene")).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("Connection unavailable");
    expect(screen.getByRole("button", { name: `Copy the command ${START}` })).toBeInTheDocument();
  });

  it("shows a Heinzelmännchen searching with a looking glass while connecting", async () => {
    mockApi(shell);
    mount(() => new Promise<ProbeResult>(() => undefined));
    await passes(0);
    expect(screen.getByTestId("connection-scene")).toBeInTheDocument();
    expect(screen.getByTestId("connection-scene").querySelector("svg")).toBeInTheDocument();
  });

  it("names the current command, never the old one", () => {
    expect(START).toMatch(/^(hz ui serve|make web-dev)$/);
    expect(START).not.toBe("hz ui");
  });

  it("distinguishes offline hints from a failed remote probe and never offers a local command remotely", async () => {
    expect(["localhost", "127.0.0.1", "[::1]"].every(isLocalLoopback)).toBe(true);
    expect(["mini.tailnet.ts.net", "127.0.0.1.example", "192.168.1.2"].some(isLocalLoopback)).toBe(false);
    const online = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    mount(
      async () => gone,
      createSplashStore(),
      () => undefined,
      "mini.tailnet.ts.net",
    );
    await passes(GIVE_UP_MS + 100);
    expect(screen.getByRole("alert")).toHaveTextContent("browser reports that this device is offline");
    expect(screen.getByRole("alert")).toHaveTextContent("Tailscale");
    expect(screen.queryByText(START)).toBeNull();
    online.mockReturnValue(true);
    window.dispatchEvent(new Event("online"));
    await passes(0);
    expect(screen.getByRole("alert")).toHaveTextContent("could not reach its server");
    online.mockRestore();
  });

  it("shows real checking state and never starts a second probe when Try now is pressed", async () => {
    let finish: (result: ProbeResult) => void = () => undefined;
    let calls = 0;
    let pending = false;
    const probe = vi.fn(() => {
      calls++;
      return pending
        ? new Promise<ProbeResult>((resolve) => {
            finish = resolve;
          })
        : Promise.resolve(gone);
    });
    mount(probe);
    await passes(GIVE_UP_MS + 100);
    pending = true;
    fireEvent.click(screen.getByRole("button", { name: "Try now" }));
    await passes(0);
    expect(within(screen.getByRole("alert")).getByRole("status")).toHaveTextContent("Checking connection…");
    const count = calls;
    fireEvent.click(screen.getByRole("button", { name: "Try now" }));
    window.dispatchEvent(new Event("online"));
    await passes(0);
    expect(calls).toBe(count);
    await act(async () => finish(gone));
    expect(within(screen.getByRole("alert")).getByRole("status")).toHaveTextContent(/Next try in \d+s/);
  });

  it("keeps asking with bounded waits for as long as hz is down, then opens the app by itself", async () => {
    let calls = 0;
    const probe = vi.fn(async (): Promise<ProbeResult> => (++calls > 12 ? ok : gone));
    mount(probe);
    await passes(GIVE_UP_MS + 100);
    expect(screen.getByRole("alert")).toHaveTextContent("Connection unavailable");
    await passes(10 * 60_000);
    expect(calls).toBeGreaterThan(12);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("leaves a mounted workspace and its recovery probes under host control", async () => {
    vi.stubGlobal("heinzelDesktop", { workspaces: { open: vi.fn() } });
    try {
      const probe = vi.fn(async () => gone);
      const store = ready();
      mount(probe, store);
      await act(async () => store.send({ type: "suspect" }));
      await passes(60_000);
      expect(probe).not.toHaveBeenCalled();
      expect(store.get().phase).toBe("ready");
    } finally {
      Reflect.deleteProperty(window, "heinzelDesktop");
    }
  });

  it("loads the new app when hz comes back as another version than this page last knew", async () => {
    localStorage.setItem("hz.splash", JSON.stringify({ version: "0.9.21" }));
    const reload = vi.fn();
    let calls = 0;
    mount(async () => (++calls > 2 ? { kind: "ok", info: { version: "0.9.22" } } : gone), createSplashStore(), reload);
    await passes(60_000);
    expect(reload).toHaveBeenCalledTimes(1);
    expect(JSON.parse(localStorage.getItem("hz.splash") ?? "{}").version).toBe("0.9.22");
    localStorage.clear();
  });

  it("shows no remembered version while hz cannot be reached: an old build's number is not the one connecting", async () => {
    // index.html paints the last start's version before the app loads; a phone that cannot reach hz cleared nothing.
    const shown = () => document.getElementById("splash-version");
    (shown() as HTMLElement).textContent = "v0.7.30";
    let calls = 0;
    mount(async () => (++calls > 2 ? ok : gone));
    await passes(1);
    expect(shown()?.textContent).toBe("");
    await passes(60_000);
    expect(shown()?.textContent).toBe("v0.9.1"); // hz's own, once it answers
  });

  it("gives up a question hz never answers, so the next one can reach it, and logs why", async () => {
    // A dead connection on a VPN: the request neither answers nor fails until it is aborted.
    const fetcher = vi.spyOn(globalThis, "fetch").mockImplementation(
      (input) =>
        new Promise((_resolve, reject) => {
          const signal = input instanceof Request ? input.signal : undefined;
          signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
        }),
    );
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const debug = vi.spyOn(console, "debug").mockImplementation(() => undefined);
    try {
      let answer: ProbeResult | undefined;
      void probeServer().then((result) => {
        answer = result;
      });
      await passes(PROBE_TIMEOUT_MS - 1);
      expect(answer).toBeUndefined();
      await passes(1);
      expect(answer).toEqual({ kind: "unreachable", slow: true });
      expect(JSON.parse(String(debug.mock.calls.at(-1)?.[0]))).toEqual({
        event: "web.splash.probe",
        operation: "web.splash",
        step: "probe",
        phase: "start",
      });
      expect(JSON.parse(String(warn.mock.calls.at(-1)?.[0]))).toMatchObject({
        event: "web.splash.probe",
        phase: "end",
        outcome: "error",
        reason: "timeout",
        error_type: "AbortError",
        duration_ms: PROBE_TIMEOUT_MS,
      });
    } finally {
      fetcher.mockRestore();
      warn.mockRestore();
      debug.mockRestore();
    }
  });

  it("logs an answered question as an ok outcome", async () => {
    const info = vi.spyOn(console, "info").mockImplementation(() => undefined);
    vi.spyOn(console, "debug").mockImplementation(() => undefined);
    try {
      const answer = await probeServer();
      expect(answer.kind).toBe("ok");
      expect(JSON.parse(String(info.mock.calls.at(-1)?.[0]))).toMatchObject({
        event: "web.splash.probe",
        operation: "web.splash",
        step: "probe",
        phase: "end",
        outcome: "ok",
      });
    } finally {
      vi.restoreAllMocks();
    }
  });

  it("does not reload when hz comes back as the same version", async () => {
    localStorage.setItem("hz.splash", JSON.stringify({ version: "0.9.1" }));
    const reload = vi.fn();
    let calls = 0;
    mount(async () => (++calls > 2 ? ok : gone), createSplashStore(), reload);
    await passes(60_000);
    expect(reload).not.toHaveBeenCalled();
    localStorage.clear();
  });

  it("doesn't give up before hz was asked, however long the page took to load", async () => {
    started = Date.now() - 2 * GIVE_UP_MS; // the bundle took 16 s
    let answer: (result: ProbeResult) => void = () => undefined;
    mount(() => new Promise<ProbeResult>((resolve) => (answer = resolve)));
    await passes(1_000);
    expect(screen.queryByRole("alert")).toBeNull();
    await act(async () => answer(gone));
    await passes(0);
    expect(screen.getByRole("alert")).toHaveTextContent("Connection unavailable");
  });

  it("says to sign in again, with the command, when hz refuses the token, and stops asking", async () => {
    const probe = vi.fn(async (): Promise<ProbeResult> => ({ kind: "refused" }));
    mount(probe);
    await passes(0);
    expect(screen.getByRole("alert")).toHaveTextContent("Sign in again");
    expect(screen.getByRole("alert")).toHaveTextContent("press Ctrl+C");
    expect(screen.getByRole("alert")).toHaveTextContent("because Heinzel was updated or started again"); // and why
    await passes(GIVE_UP_MS * 2);
    expect(probe).toHaveBeenCalledTimes(1); // a new link is needed: asking again won't help
    vi.useRealTimers(); // axe waits on real timers
    await expectAccessible(splash());
  });

  it("offers a paste field for the printed link, and wording for an app without an address bar", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("standalone"),
      addEventListener() {},
      removeEventListener() {},
    }));
    const probe = vi.fn(async (): Promise<ProbeResult> => ({ kind: "refused" }));
    mount(probe);
    await passes(0);
    expect(screen.getByRole("alert")).toHaveTextContent("no address bar");
    expect(screen.getByLabelText("Paste the link `hz ui serve` printed")).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("signs in from a pasted link only for this page's own address", () => {
    const here = { origin: "http://127.0.0.1:8737" } as Location;
    expect(signInFromLink(" http://127.0.0.1:8737/#token=abc_DEF ", here)).toEqual({
      ok: true,
      hash: "#token=abc_DEF",
    });
    expect(signInFromLink("http://127.0.0.1:9999/#token=abc", here)).toEqual({ ok: false, reason: "elsewhere" });
    expect(signInFromLink("http://127.0.0.1:8737/", here)).toEqual({ ok: false, reason: "invalid" });
    expect(signInFromLink("not a link", here)).toEqual({ ok: false, reason: "invalid" });
  });

  it("asks for the host's sign-in link on a new native remote connection", async () => {
    vi.stubGlobal("heinzelDesktop", { remoteWorkspace: true });
    try {
      mount(async () => ({ kind: "refused" }));
      await passes(0);
      expect(screen.getByRole("alert")).toHaveTextContent("Ask your host for the private sign-in link");
      expect(screen.getByLabelText("Private sign-in link")).toBeVisible();
      expect(screen.getByRole("button", { name: "Sign in" })).toBeVisible();
      expect(screen.queryByText(/press Ctrl\+C/)).not.toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("accepts only the loaded workspace's sign-in link on a fresh native launch", () => {
    vi.stubGlobal("heinzelDesktop", { remoteWorkspace: true });
    try {
      render(<App hasToken={false} />);
      const field = screen.getByLabelText("Private sign-in link");
      expect(field).toHaveAttribute("type", "password");
      const submit = screen.getByRole("button", { name: "Sign in" });
      fireEvent.change(field, { target: { value: "https://other.example/#token=fixture" } });
      fireEvent.click(submit);
      expect(screen.getByRole("alert")).toHaveTextContent(`Use the sign-in link for ${window.location.origin}`);
      expect(window.location.hash).toBe("");
      fireEvent.change(field, { target: { value: `${window.location.origin}/#token=fixture` } });
      fireEvent.click(submit);
      expect(window.location.hash).toBe("#token=fixture");
    } finally {
      window.history.replaceState({}, "", window.location.pathname);
      vi.unstubAllGlobals();
    }
  });

  it("ignores a blip, but comes back over the app when hz is gone, and gives focus back when it returns", async () => {
    let answer: ProbeResult = ok;
    const probe = vi.fn(async (): Promise<ProbeResult> => answer);
    const store = ready();
    const { refresh } = mount(probe, store);
    await passes(1_000);
    expect(splash().hidden).toBe(true);
    const input = document.createElement("input"); // the chat's box, say
    document.getElementById("root")?.append(input);
    input.focus();
    answer = gone;
    probe.mockImplementationOnce(async () => gone).mockImplementationOnce(async () => ok);
    act(() => store.send({ type: "suspect" }));
    await passes(600);
    expect(store.get().phase).toBe("ready"); // one failed answer, then hz was there: a blip
    act(() => store.send({ type: "suspect" }));
    await passes(600);
    expect(splash().hidden).toBe(false);
    expect(line()).toBe("Reconnecting to hz…");
    answer = ok;
    await passes(1_000);
    expect(store.get().phase).toBe("ready");
    expect(refresh).toHaveBeenCalled();
    await passes(600);
    expect(splash().hidden).toBe(true);
    expect(document.activeElement).toBe(input);
  });

  it.each([
    ["another version", { instance: "b", version: "0.9.2" }, true],
    ["the same version, started again", { instance: "b", version: "0.9.1" }, true],
    ["a server that names no instance, of another version", { version: "0.9.2" }, true],
    ["the very same server", { instance: "a", version: "0.9.1" }, false],
    ["a server that tells neither", undefined, false],
  ])("reads everything again when %s answers, though no question failed", async (_name, info, again) => {
    let answer: ProbeResult = { kind: "ok", info: { instance: "a", version: "0.9.1" } };
    const store = createSplashStore();
    const { refresh } = mount(async () => answer, store);
    act(() => store.send({ type: "themed" }));
    await passes(1_000);
    expect(store.get().phase).toBe("ready");
    expect(refresh).not.toHaveBeenCalled(); // the first answer is no change
    answer = { kind: "ok", info };
    act(() => store.send({ type: "suspect" }));
    await passes(1_000);
    expect(store.get().phase).toBe("ready");
    expect(refresh).toHaveBeenCalledTimes(again ? 1 : 0);
    answer = { kind: "ok", info: { instance: "a", version: "0.9.1" } };
    act(() => store.send({ type: "suspect" }));
    await passes(1_000);
    expect(refresh).toHaveBeenCalledTimes(again ? 2 : 0); // compared with the last one that said who it is
  });

  it("in the Mac and iPhone apps notices a replaced hz too, and leaves an hz that is gone to the app", async () => {
    vi.stubGlobal("heinzelDesktop", { workspaces: { open: async () => true, currentName: async () => "Mine" } });
    let answer: ProbeResult = { kind: "ok", info: { instance: "a", version: "0.9.1" } };
    const store = createSplashStore();
    const { refresh } = mount(async () => answer, store);
    act(() => store.send({ type: "themed" }));
    await passes(1_000);
    for (const other of [{ kind: "unreachable" }, { kind: "refused" }] satisfies ProbeResult[]) {
      answer = other;
      act(() => store.send({ type: "reopened" }));
      await passes(2_000);
      expect(store.get().phase).toBe("ready");
      expect(document.getElementById("splash")).not.toBeVisible();
    }
    expect(refresh).not.toHaveBeenCalled();
    answer = { kind: "ok", info: { instance: "b", version: "0.9.2" } };
    act(() => store.send({ type: "reopened" }));
    await passes(1_000);
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("shows the version of an hz that was replaced between two questions", async () => {
    sessionStorage.setItem("hz.token", "test-token");
    let running = { instance: "a", version: "0.9.1" };
    mockApi({
      ...shell,
      "/api/system/theme/list": themeList("acme"),
      "/api/lifecycle": () => ({ ...running, restartable: true }),
      "/api/system/info": () => ({ version: running.version }),
    });
    render(<App hasToken />, { container: document.getElementById("root") as HTMLElement });
    await passes(1_000);
    expect(screen.getByRole("contentinfo")).toHaveTextContent("0.9.1");
    running = { instance: "b", version: "0.9.2" };
    act(() => pageSplash.send({ type: "suspect" }));
    await passes(2_000);
    expect(screen.getByRole("contentinfo")).toHaveTextContent("0.9.2");
  });

  it("uses the answer to the early question once: later ones notice that hz is gone", async () => {
    sessionStorage.setItem("hz.token", "test-token");
    mockApi({ ...shell, "/api/lifecycle": { instance: "a", version: "0.9.1", restartable: true } });
    askEarly();
    const store = createSplashStore();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <Splash store={store} now={now} reload={() => undefined} />
      </QueryClientProvider>,
      { container: document.getElementById("root") as HTMLElement },
    );
    act(() => store.send({ type: "themed" }));
    await passes(1_000);
    expect(store.get().phase).toBe("ready");
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.reject(new TypeError("Failed to fetch"))),
    );
    act(() => store.send({ type: "suspect" }));
    await passes(3_000);
    expect(store.get().phase).toBe("reconnecting");
  });

  it("gives up on a lost hz GIVE_UP_MS after it went, not after the page loaded", async () => {
    const store = ready();
    mount(
      vi.fn(async () => gone),
      store,
    );
    await passes(20_000);
    act(() => store.send({ type: "suspect" }));
    await passes(600 + GIVE_UP_MS - 200);
    expect(line()).toBe("Reconnecting to hz…");
    await passes(400);
    expect(screen.getByRole("alert")).toHaveTextContent("Connection unavailable");
  });

  it("shows the restart's line until the reload", async () => {
    const { store } = mount(vi.fn(async () => ok));
    act(() => store.send({ type: "themed" }));
    await passes(1_000);
    act(() => store.send({ type: "restart", at: now() }));
    await passes(5_000);
    expect(splash().hidden).toBe(false);
    expect(line()).toBe("Restarting hz…");
    act(() => store.send({ type: "restart-failed" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Connection unavailable");
  });

  it("goes at once when the page has no token, which says how to get one", async () => {
    render(<SplashGone store={createSplashStore()} now={now} />);
    await passes(600);
    expect(splash().hidden).toBe(true);
  });
});
