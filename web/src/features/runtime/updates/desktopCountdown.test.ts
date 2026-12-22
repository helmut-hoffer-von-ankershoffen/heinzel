import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { UpdateStatus } from "./controller";
import { desktopRestartTarget, localMacClient, restartRefused, useDesktopCountdown } from "./desktopCountdown";
import { registerAppUse } from "./work";

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("starts at 30 seconds and restarts only once across two windows", () => {
  const restart = vi.fn();
  const first = renderHook(() => useDesktopCountdown("native:0.9.58:0.9.59", true, true, restart));
  const second = renderHook(() => useDesktopCountdown("native:0.9.58:0.9.59", true, true, restart));
  expect(first.result.current.seconds).toBe(30);
  expect(second.result.current.seconds).toBe(30);
  act(() => vi.advanceTimersByTime(29_000));
  expect(first.result.current.seconds).toBe(1);
  expect(restart).not.toHaveBeenCalled();
  act(() => vi.advanceTimersByTime(1_000));
  expect(restart).toHaveBeenCalledTimes(1);
});

it("keeps a cancelled restart manual across reloads but offers a subsequent version", () => {
  const restart = vi.fn();
  const first = renderHook(() => useDesktopCountdown("electron:0.9.58:0.9.59", true, true, restart));
  act(() => first.result.current.cancel());
  first.unmount();
  const reloaded = renderHook(() => useDesktopCountdown("electron:0.9.58:0.9.59", true, true, restart));
  expect(reloaded.result.current.manual).toBe(true);
  act(() => vi.advanceTimersByTime(60_000));
  expect(restart).not.toHaveBeenCalled();
  const next = renderHook(() => useDesktopCountdown("electron:0.9.58:0.9.60", true, true, restart));
  expect(next.result.current.seconds).toBe(30);
});

it("waits for idle and does not restart after automatic updates are disabled", () => {
  const restart = vi.fn();
  const page = renderHook(({ enabled, idle }) => useDesktopCountdown("native:test", enabled, idle, restart), {
    initialProps: { enabled: true, idle: false },
  });
  act(() => vi.advanceTimersByTime(35_000));
  expect(page.result.current.seconds).toBeNull();
  page.rerender({ enabled: true, idle: true });
  expect(page.result.current.seconds).toBe(30);
  page.rerender({ enabled: false, idle: true });
  act(() => vi.advanceTimersByTime(35_000));
  expect(restart).not.toHaveBeenCalled();
  page.rerender({ enabled: true, idle: true });
  expect(page.result.current.seconds).toBe(30);
  expect(restart).not.toHaveBeenCalled();
});

it("recognizes the published native Mac bridge before clientOS was added", () => {
  vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", lifecycle: () => {} });
  expect(localMacClient()).toBe("native");
  vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", mobileWorkspace: true });
  expect(localMacClient()).toBeNull();
});

it("does not use a remote workspace or an iPhone as a Mac update authority", () => {
  vi.stubGlobal("heinzelDesktop", { clientOS: "macOS", clientFlavor: "electron", remoteWorkspace: true });
  expect(localMacClient()).toBeNull();
  vi.stubGlobal("heinzelDesktop", { clientOS: "iOS", clientFlavor: "native" });
  expect(localMacClient()).toBeNull();
});

it("keeps the timer and cancellation when storage is readable but full", () => {
  const write = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new DOMException("Full", "QuotaExceededError");
  });
  const restart = vi.fn();
  try {
    const timer = renderHook(() => useDesktopCountdown("native:full-storage", true, true, restart));
    act(() => vi.advanceTimersByTime(10_000));
    expect(timer.result.current.seconds).toBe(20);
    act(() => timer.result.current.cancel());
    act(() => vi.advanceTimersByTime(30_000));
    expect(timer.result.current.manual).toBe(true);
    expect(restart).not.toHaveBeenCalled();
  } finally {
    write.mockRestore();
  }
});

it("counts down once per attempt the server allows, and not while it holds the next one", () => {
  vi.stubGlobal("heinzelDesktop", { clientOS: "macOS", clientFlavor: "native" });
  const target = (held: boolean, failures: number) =>
    desktopRestartTarget({
      current: "0.9.60",
      desktop: { version: "0.9.59", variant: "native", behind: true, held, failures },
    } as UpdateStatus);
  expect(target(false, 0)).toBe("native:0.9.59:0.9.60");
  expect(target(true, 1)).toBeNull();
  expect(target(false, 1)).toBe("native:0.9.59:0.9.60:1");
  expect(target(false, 2)).toBe("native:0.9.59:0.9.60:2");
});

it("counts 30 seconds anew after a clock that was ahead, and tries a refused restart again", () => {
  const restart = vi.fn();
  const right = Date.now();
  vi.setSystemTime(right + 365 * 86_400_000);
  const ahead = renderHook(() => useDesktopCountdown("native:ahead", true, true, restart));
  act(() => vi.advanceTimersByTime(5_000));
  ahead.unmount();
  vi.setSystemTime(right);
  const page = renderHook(() => useDesktopCountdown("native:ahead", true, true, restart));
  expect(page.result.current.seconds).toBe(30);
  act(() => vi.advanceTimersByTime(30_000));
  expect(restart).toHaveBeenCalledTimes(1);
  vi.setSystemTime(right + 365 * 86_400_000);
  restartRefused("native:ahead");
  page.unmount();
  vi.setSystemTime(right + 60_000);
  const again = renderHook(() => useDesktopCountdown("native:ahead", true, true, restart));
  expect(again.result.current.seconds).toBe(30);
});

function view(state: "visible" | "hidden"): void {
  vi.spyOn(document, "visibilityState", "get").mockReturnValue(state);
  document.dispatchEvent(new Event("visibilitychange"));
}

describe("behind a locked screen", () => {
  const TARGET = "native:0.9.59:0.9.60";
  const show = (target: string | null, restart: () => void) =>
    renderHook(({ target }) => useDesktopCountdown(target, true, true, restart), { initialProps: { target } });
  /** macOS stops the page's timers; only the clock goes on. */
  const sleep = (ms: number) => vi.setSystemTime(Date.now() + ms);

  beforeEach(() => sessionStorage.clear());
  afterEach(() => vi.restoreAllMocks());

  it("restarts the app at the first wake: the time it was hidden is the countdown", () => {
    const restart = vi.fn();
    const page = show(null, restart);
    act(() => view("hidden"));
    sleep(5 * 60_000);
    page.rerender({ target: TARGET }); // awake for a moment, and hz is newer than the app
    act(() => vi.advanceTimersByTime(2_000));
    expect(restart).toHaveBeenCalledTimes(1);
  });

  it("remembers it over the reload that brings the new page", () => {
    const restart = vi.fn();
    const old = show(null, restart);
    act(() => view("hidden"));
    old.unmount();
    sleep(5 * 60_000);
    show(TARGET, restart);
    act(() => vi.advanceTimersByTime(2_000));
    expect(restart).toHaveBeenCalledTimes(1);
  });

  it("asks the app first, and waits while it is in use", async () => {
    let used = true;
    vi.stubGlobal("heinzelDesktop", { clientOS: "macOS", clientFlavor: "native", inUse: async () => used });
    const restart = vi.fn();
    const page = show(null, restart);
    act(() => view("hidden"));
    sleep(5 * 60_000);
    page.rerender({ target: TARGET });
    await act(() => vi.advanceTimersByTimeAsync(4_000));
    expect(restart).not.toHaveBeenCalled();
    used = false;
    await act(() => vi.advanceTimersByTimeAsync(25_000));
    expect(restart).not.toHaveBeenCalled();
    await act(() => vi.advanceTimersByTimeAsync(12_000));
    expect(restart).toHaveBeenCalledTimes(1);
  });

  it("counts 30 seconds from the end of a chat's answer or a meeting's countdown", () => {
    const restart = vi.fn();
    const page = renderHook(({ idle }) => useDesktopCountdown(TARGET, true, idle, restart), {
      initialProps: { idle: false },
    });
    act(() => view("hidden"));
    act(() => vi.advanceTimersByTime(5 * 60_000));
    page.rerender({ idle: true });
    act(() => vi.advanceTimersByTime(28_000));
    expect(restart).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(4_000));
    expect(restart).toHaveBeenCalledTimes(1);
  });

  it("counts 30 seconds from the moment the music is paused", () => {
    let plays = true;
    const stop = registerAppUse(() => plays);
    const restart = vi.fn();
    show(TARGET, restart);
    act(() => view("hidden"));
    act(() => vi.advanceTimersByTime(5 * 60_000));
    plays = false;
    act(() => vi.advanceTimersByTime(28_000));
    expect(restart).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(4_000));
    expect(restart).toHaveBeenCalledTimes(1);
    stop();
  });

  it.each([
    ["was hidden for a moment only", 5_000, () => {}],
    ["wakes because the screen was unlocked", 300_000, () => view("visible")],
    ["is used although it says hidden", 300_000, () => window.dispatchEvent(new Event("pointerdown"))],
  ])("counts the full 30 seconds in a window that %s", (_why, hidden, then) => {
    const restart = vi.fn();
    const page = show(null, restart);
    act(() => view("hidden"));
    sleep(hidden);
    page.rerender({ target: TARGET });
    act(() => then());
    act(() => vi.advanceTimersByTime(2_000));
    expect(page.result.current.seconds).toBeGreaterThan(25);
    act(() => vi.advanceTimersByTime(25_000));
    expect(restart).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(4_000));
    expect(restart).toHaveBeenCalledTimes(1);
  });
});
