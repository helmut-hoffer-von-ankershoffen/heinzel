// The night of 22 December (bead heinzel-management-bc8p1): hz updated itself, one daemon job ran every minute, the
// screen was locked and the app's window stayed open untouched. The app must follow then, and never over someone's use.
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TYPING_MS } from "./appUse";
import type { UpdateStatus } from "./controller";
import { appWord, desktopRestartTarget, restartRefused, useDesktopCountdown } from "./desktopCountdown";
import { updateStatusPoll } from "./statusQuery";
import { registerAppUse, registerReloadHold } from "./work";

const album = { playing: false };

const realTurn = globalThis.setImmediate.bind(globalThis); // before the fake timers take its place

const TARGET = "native:0.9.99rc16:0.9.99rc21";
let inUse: ReturnType<typeof vi.fn<() => Promise<boolean>>>;

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  sessionStorage.clear();
  album.playing = false;
  inUse = vi.fn(async () => false);
  vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", clientOS: "macOS", inUse });
});

afterEach(() => {
  document.body.replaceChildren();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/**
 * Time passes from one moment with timers to the next, and what was promised settles after each. Timers due at the same
 * moment run together, so an answer counts from the look after it. `advanceTimersByTimeAsync` takes a real turn of the
 * event loop for every timer instead: 18,000 for an hour, which a busy Mac made 49 s of waiting out of 0.8 s of work
 * (bead heinzel-management-9ixs0).
 */
const settle = async () => {
  for (let promise = 0; promise < 10; promise++) await Promise.resolve();
};
const wait = (ms: number) =>
  act(async () => {
    await settle();
    let passed = false;
    window.setTimeout(() => (passed = true), ms);
    while (!passed) {
      vi.advanceTimersToNextTimer();
      await settle();
    }
  });
/** Asking the desktop, up to a second, the 30 seconds of the countdown, and the look that ends it. */
const COUNTED_DOWN = 32_000;
const follow = (restart = vi.fn()) => {
  const page = renderHook(({ idle }) => useDesktopCountdown(TARGET, true, idle, restart), {
    initialProps: { idle: true },
  });
  return { ...page, restart };
};

it("follows within two minutes while a daemon job runs for 40 seconds of every minute and the screen is locked", async () => {
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
  // What the server of that night answered, second by second, as the page reads it.
  const answer = (second: number): Partial<UpdateStatus> => ({ idle: second % 60 >= 40, app_idle: true });
  const idle = (second: number) => (answer(second).app_idle ?? answer(second).idle) !== false;
  const { restart, rerender } = follow();
  for (let second = 0; second < 120; second += 2) {
    rerender({ idle: idle(second) });
    await wait(2_000);
  }
  expect(restart).toHaveBeenCalledTimes(1);
});

it("never restarts under someone who types, and does so once they stopped", async () => {
  const { restart, result } = follow();
  for (let second = 0; second < 300; second += 10) {
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "a", bubbles: true }));
    await wait(10_000);
  }
  expect(result.current.seconds).toBeNull();
  expect(restart).not.toHaveBeenCalled();
  await wait(TYPING_MS + COUNTED_DOWN);
  expect(restart).toHaveBeenCalledTimes(1);
});

it("remembers typing across the page's own reload after the update", async () => {
  follow().unmount();
  sessionStorage.setItem("hz.update.typedAt", String(Date.now() - 1_000));
  const { restart } = follow();
  await wait(60_000);
  expect(restart).not.toHaveBeenCalled();
});

it("takes no turn of the real event loop for each timer of an hour", async () => {
  let turns = 0;
  let counting = true;
  const count = () => {
    turns++;
    if (counting) realTurn(count);
  };
  follow();
  realTurn(count);
  await wait(3_600_000);
  counting = false;
  expect(turns).toBeLessThan(100);
});

it("keeps text left in a field, until it is submitted or cleared", async () => {
  const { restart } = follow();
  const field = document.createElement("input");
  document.body.append(field);
  field.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
  field.value = "half a sentence";
  field.dispatchEvent(new Event("input", { bubbles: true }));
  await wait(3_600_000);
  expect(restart).not.toHaveBeenCalled();
  field.value = "";
  await wait(COUNTED_DOWN);
  expect(restart).toHaveBeenCalledTimes(1);
});

it("waits while music plays", async () => {
  album.playing = true;
  const quiet = registerAppUse(() => album.playing);
  const { restart } = follow();
  await wait(3_600_000);
  expect(restart).not.toHaveBeenCalled();
  album.playing = false;
  await wait(COUNTED_DOWN);
  expect(restart).toHaveBeenCalledTimes(1);
  quiet();
});

it.each<[string, () => Promise<boolean>]>([
  ["is in use", async () => true],
  ["can't tell", () => Promise.reject(new Error("gone"))],
  ["never answers", () => new Promise(() => {})],
])("waits while the desktop %s", async (_name, answer) => {
  inUse.mockImplementation(answer);
  const { restart } = follow();
  await wait(600_000);
  expect(restart).not.toHaveBeenCalled();
  inUse.mockResolvedValue(false);
  await wait(41_000);
  expect(restart).toHaveBeenCalledTimes(1);
});

it("stops the countdown when the desktop no longer answers", async () => {
  const { restart, result } = follow();
  await wait(10_000);
  expect(result.current.seconds).not.toBeNull();
  inUse.mockImplementation(() => new Promise(() => {}));
  await wait(600_000);
  expect(result.current.seconds).toBeNull();
  expect(restart).not.toHaveBeenCalled();
});

it("asks the desktop only while nothing else holds a restart that is wanted", async () => {
  const none = renderHook(() => useDesktopCountdown(null, true, true, vi.fn()));
  const off = renderHook(() => useDesktopCountdown(TARGET, false, true, vi.fn()));
  await wait(60_000);
  none.unmount();
  off.unmount();
  const { rerender, result } = follow();
  rerender({ idle: false });
  inUse.mockClear(); // it was asked at the first look, while it was idle
  await wait(60_000);
  expect(inUse).not.toHaveBeenCalled();
  rerender({ idle: true });
  await wait(5_000);
  expect(inUse).toHaveBeenCalled();
  act(() => result.current.cancel());
  await wait(1_000);
  inUse.mockClear();
  await wait(60_000);
  expect(inUse).not.toHaveBeenCalled();
});

it.each([
  [[{ url: "https://example.test/form" }], 0],
  [[{ url: "" }], 1],
])("takes an older app's open browser pages %j as use", async (tabs, restarts) => {
  const browser = vi.fn(async () => ({ tabs }));
  vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", clientOS: "macOS", browser });
  const { restart } = follow();
  await wait(60_000);
  expect(restart).toHaveBeenCalledTimes(restarts);
  expect(browser).toHaveBeenCalledWith({ action: "tabs" });
});

/** What macOS tells the page: hidden behind a locked screen and in a covered or closed window. */
const inView = (visible: boolean) =>
  vi.spyOn(document, "visibilityState", "get").mockReturnValue(visible ? "visible" : "hidden");
/** The page sleeps: the clock goes on, its timers don't. */
const sleep = (ms: number) => vi.setSystemTime(Date.now() + ms);
/** 22 December, 05:00 to 06:30: a hidden page ran for about 5 seconds in every 5 minutes. */
const wakes = async (times: number) => {
  for (let wake = 0; wake < times; wake++) {
    sleep(295_000);
    await wait(5_000);
  }
};

it("follows a page that is awake for 5 seconds in every 5 minutes", async () => {
  inView(false);
  const { restart } = follow();
  await wait(5_000);
  await wakes(2);
  expect(restart).toHaveBeenCalledTimes(1);
  await wakes(24);
  expect(restart).toHaveBeenCalledTimes(1);
});

it("never restarts on what the desktop said before the page slept", async () => {
  inView(false);
  const { restart } = follow();
  await wait(5_000);
  // While the page slept someone came back: the answer takes a second and says so.
  inUse.mockImplementation(() => new Promise((resolve) => setTimeout(() => resolve(true), 1_000)));
  await wakes(3);
  expect(restart).not.toHaveBeenCalled();
  inUse.mockImplementation(() => new Promise((resolve) => setTimeout(() => resolve(false), 1_000)));
  await wakes(3);
  expect(restart).toHaveBeenCalledTimes(1);
});

it("does not count an answer that was on its way when the page fell asleep", async () => {
  inView(false);
  const { restart } = follow();
  await wait(4_500);
  let late: (used: boolean) => void = () => {};
  inUse.mockImplementationOnce(() => new Promise((resolve) => (late = resolve)));
  await wait(1_000);
  inUse.mockImplementation(() => new Promise(() => {}));
  sleep(295_000);
  late(false);
  await wait(3_500);
  expect(restart).not.toHaveBeenCalled();
});

it("shows the full countdown again, with its cancel, when the window is in view as the page wakes", async () => {
  inView(false);
  const { restart, result } = follow();
  await wait(5_000);
  sleep(295_000);
  inView(true);
  await wait(500);
  expect(result.current.seconds).toBe(30);
  await wait(28_000);
  expect(restart).not.toHaveBeenCalled();
  act(() => result.current.cancel());
  await wait(3_600_000);
  expect(restart).not.toHaveBeenCalled();
});

it.each(["pointermove", "keydown", "focus"])("starts over for someone whose %s follows the wake", async (name) => {
  inView(false);
  const { restart, result } = follow();
  await wait(5_000);
  sleep(295_000);
  // The desktop's answer takes a moment; the person is quicker.
  inUse.mockImplementation(() => new Promise((resolve) => setTimeout(() => resolve(false), 1_000)));
  window.dispatchEvent(new Event(name));
  await wait(2_500);
  expect(result.current.seconds).toBeGreaterThan(25);
  await wait(20_000);
  expect(restart).not.toHaveBeenCalled();
  await wait(12_000);
  expect(restart).toHaveBeenCalledTimes(1);
});

it("starts over when the window comes into view just before the end, and goes on once it is hidden", async () => {
  inView(false);
  const { restart, result } = follow();
  await wait(29_000);
  inView(true);
  document.dispatchEvent(new Event("visibilitychange"));
  await wait(500);
  expect(result.current.seconds).toBe(30);
  inView(false);
  await wait(28_000);
  expect(restart).not.toHaveBeenCalled();
  await wait(3_000);
  expect(restart).toHaveBeenCalledTimes(1);
});

it("shows a countdown that ran out before the page reloaded in full", async () => {
  localStorage.setItem("hz.update.desktopCountdown", JSON.stringify({ target: TARGET, deadline: Date.now() - 1 }));
  inView(true);
  const { restart, result } = follow();
  await wait(2_000);
  expect(result.current.seconds).toBeGreaterThan(25);
  expect(restart).not.toHaveBeenCalled();
});

it("shows the full countdown at every return of someone who looks briefly and moves the pointer", async () => {
  inView(false);
  const { restart, result } = follow();
  await wait(5_000);
  for (let look = 0; look < 6; look++) {
    sleep(295_000);
    inView(true);
    await wait(500); // the page notices the window first
    window.dispatchEvent(new Event("pointermove"));
    await wait(1_000);
    expect(result.current.seconds).toBeGreaterThan(28);
    await wait(3_500);
    expect(restart).not.toHaveBeenCalled();
    inView(false);
  }
  await wait(40_000);
  expect(restart).toHaveBeenCalledTimes(1);
});

it("does not go on for as long as the pointer moves", async () => {
  inView(true);
  const { restart } = follow();
  for (let second = 0; second < 70; second++) {
    window.dispatchEvent(new Event("pointermove"));
    await wait(1_000);
  }
  expect(restart).toHaveBeenCalledTimes(1);
});

it("follows in the end even when a page that keeps sleeping says it is in view", async () => {
  inView(true);
  const { restart } = follow();
  await wait(5_000);
  await wakes(5);
  expect(restart).toHaveBeenCalledTimes(1);
});

it("tries again later when the server refused, but not after a cancel", async () => {
  const restart = vi.fn(() => restartRefused(TARGET));
  const { result } = follow(restart);
  await wait(COUNTED_DOWN);
  expect(restart).toHaveBeenCalledTimes(1);
  await wait(9 * 60_000);
  expect(restart).toHaveBeenCalledTimes(1);
  await wait(2 * 60_000);
  expect(restart).toHaveBeenCalledTimes(2);
  await wait(9.5 * 60_000 + 10_000);
  act(() => result.current.cancel());
  await wait(3_600_000);
  expect(restart).toHaveBeenCalledTimes(2);
});

/** The footer as it runs in the app: it asks hz, and restarts the app on what hz says. */
const asking = (answer: (ask: number, url: string) => Promise<Response>) => {
  const urls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((request: Request) => {
      urls.push(request.url);
      const reply = answer(urls.length, request.url);
      return new Promise<Response>((resolve, reject) => {
        request.signal.addEventListener("abort", () => reject(new DOMException("gone", "AbortError")));
        reply.then(resolve, reject);
      });
    }),
  );
  const client = new QueryClient();
  const restart = vi.fn();
  const page = renderHook(
    () => {
      const status = useQuery({ queryKey: ["update-status"], ...updateStatusPoll(true) }).data;
      return useDesktopCountdown(
        desktopRestartTarget(status),
        status !== undefined,
        status?.app_idle !== false,
        restart,
      );
    },
    {
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    },
  );
  return { ...page, restart, urls };
};
const BEHIND = {
  current: "0.9.99rc36",
  app_idle: true,
  desktop: { version: "0.9.99rc35", variant: "native", behind: true },
};
const never = () => new Promise<Response>(() => {});
/** An answer that needs no real turn of the event loop to be read. */
const said = (body: unknown) => ({ ok: true, json: async () => body }) as Response;

it("follows although an answer was lost while hz restarted (the Pro, 23 December, 03:23)", async () => {
  inView(false);
  const { restart, urls } = asking(async (ask) => (ask === 1 ? never() : said(BEHIND)));
  await wait(3_000);
  expect(restart).not.toHaveBeenCalled();
  await wakes(1); // awake for 5 seconds: enough for a second question, the app's answer and the restart
  expect(urls.length).toBeGreaterThan(1);
  expect(restart).toHaveBeenCalledTimes(1);
});

it("goes on asking an hz that answers nothing at all, twice for each time it is asked", async () => {
  const { restart, urls } = asking(never);
  await wait(60_000);
  expect(urls.length).toBeGreaterThanOrEqual(6);
  expect(urls.length).toBeLessThanOrEqual(9);
  expect(restart).not.toHaveBeenCalled();
});

it("tells hz that someone cancelled the restart, until the next version", async () => {
  const { urls, result } = asking(async (ask) => said(ask < 12 ? BEHIND : { ...BEHIND, current: "0.9.99rc37" }));
  await wait(10_000);
  act(() => result.current.cancel());
  await wait(6_000);
  expect(new URL(urls.at(-1) ?? "").search).toBe("?app=cancelled");
  await wait(20_000);
  expect(new URL(urls.at(-1) ?? "").search).toBe("?app=free");
});

it("does not tell hz that someone cancelled when the page restarted the app itself", async () => {
  const { restart, result } = follow();
  const said = new Set<string | null>();
  for (let second = 0; second < 60; second++) {
    await wait(1_000);
    if (restart.mock.calls.length) said.add(appWord());
  }
  expect(restart).toHaveBeenCalledTimes(1);
  expect([...said]).toEqual(["free"]);
  expect(result.current.manual).toBe(true);
  act(() => result.current.cancel());
  await wait(1_000);
  expect(appWord()).toBe("cancelled");
});

it("says free only when the desktop has just answered as well", async () => {
  expect(appWord()).toBe("unknown"); // nobody asked it: something may be open in the built-in browser
  const { urls } = asking(async () => said(BEHIND));
  await wait(5_000);
  expect(appWord()).toBe("free");
  inUse.mockImplementation(never as never);
  sleep(295_000);
  await wait(1_500);
  expect(appWord()).toBe("unknown"); // what it said before the page slept is no answer
  await wait(20_000);
  expect(appWord()).toBe("desktop"); // one that does not answer counts as in use
  expect(new URL(urls[0] ?? "").search).toBe("?app=unknown");
});

it("tells hz what of the app is in use, and only from this Mac's own app", async () => {
  album.playing = true;
  const quiet = registerAppUse(() => album.playing);
  expect(appWord()).toBe("sound");
  album.playing = false;
  let turn = true;
  const done = registerReloadHold(() => turn);
  expect(appWord()).toBe("draft");
  turn = false;
  const dialog = document.createElement("div");
  dialog.setAttribute("role", "dialog");
  document.body.append(dialog);
  expect(appWord()).toBe("dialog");
  dialog.remove();
  inUse.mockResolvedValue(true);
  const { urls } = asking(async () => said(BEHIND));
  await wait(10_000);
  expect(new URL(urls.at(-1) ?? "").search).toBe("?app=desktop");
  vi.stubGlobal("heinzelDesktop", undefined);
  expect(appWord()).toBeNull();
  quiet();
  done();
});

describe("the Mac app's own question to the page in its window", () => {
  /** What the app does while its window shows another computer: a question of its own, answered on the spot. */
  const askPage = (): string | undefined => {
    const question: { use?: string } = {};
    window.dispatchEvent(new CustomEvent("hz:app-use", { detail: question }));
    return question.use;
  };
  const remote = { clientFlavor: "native", clientOS: "macOS", remoteWorkspace: true };
  const open = () => renderHook(() => useDesktopCountdown(null, true, true, vi.fn()));

  it("is answered by another computer's page with what is in use there", async () => {
    vi.stubGlobal("heinzelDesktop", remote);
    const page = open();
    expect(askPage()).toBe("free");
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "a", bubbles: true }));
    expect(askPage()).toBe("typing");
    await wait(TYPING_MS + 1_000);
    expect(askPage()).toBe("free");
    const field = document.createElement("input");
    document.body.append(field);
    field.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
    field.value = "half a sentence";
    field.dispatchEvent(new Event("input", { bubbles: true }));
    expect(askPage()).toBe("text");
    field.remove();
    const quiet = registerAppUse(() => true);
    expect(askPage()).toBe("sound");
    quiet();
    const done = registerReloadHold(() => true);
    expect(askPage()).toBe("draft");
    done();
    const dialog = document.createElement("div");
    dialog.setAttribute("role", "dialog");
    document.body.append(dialog);
    expect(askPage()).toBe("dialog");
    dialog.remove();
    page.unmount();
    expect(askPage()).toBeUndefined(); // no workspace on the page any more: the app hears nothing and stays
  });

  it("starts nothing and says nothing to this Mac's hz from another computer's page", async () => {
    vi.stubGlobal("heinzelDesktop", remote);
    open();
    askPage();
    window.dispatchEvent(new CustomEvent("hz:app-use"));
    expect(appWord()).toBeNull();
    expect(desktopRestartTarget(BEHIND as unknown as UpdateStatus)).toBeNull();
  });

  it.each([undefined, { clientFlavor: "native", clientOS: "iPadOS" }, { clientFlavor: "electron" }])(
    "gets no answer outside the native Mac app",
    (bridge) => {
      vi.stubGlobal("heinzelDesktop", bridge);
      open();
      expect(askPage()).toBeUndefined();
    },
  );
});
