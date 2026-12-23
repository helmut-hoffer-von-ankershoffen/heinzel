// The Mac app asked hz 300 times in five minutes, all day, seen or not (bead od1te). It now asks rarely while hz says on
// the notice stream when something changed, and as before wherever that line is not there.
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useAutoUpdateStatus } from "./autoUpdateApi";
import type { UpdateStatus } from "./controller";
import { desktopRestartTarget, useDesktopCountdown } from "./desktopCountdown";
import { updateStatusPoll } from "./statusQuery";
import { updateLine, useAskOnReturn, useUpdateLine } from "./updateLine";

const PLAN = { enabled: true, phase: "idle", version: "0.9.99rc36", core: null, plugins: {} };
const HERE = {
  current: "0.9.99rc36",
  app_idle: true,
  desktop: { version: "0.9.99rc36", variant: "native", behind: false },
};
const BEHIND = { ...HERE, current: "0.9.99rc37", desktop: { ...HERE.desktop, behind: true } };
const MINUTES = 60_000;
let day = Date.UTC(2027, 0, 1);
let plan: Record<string, unknown>;
let status: Record<string, unknown>;
let asked: { path: string; at: number }[];
let pings: ReturnType<typeof setInterval>;

beforeEach(() => {
  vi.useFakeTimers();
  day += 24 * 60 * MINUTES; // what one test heard or asked for is long over in the next
  vi.setSystemTime(day);
  localStorage.clear();
  sessionStorage.clear();
  [plan, status, asked] = [PLAN, HERE, []];
  vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", clientOS: "macOS", inUse: async () => false });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => {
      const path = new URL(request.url).pathname;
      asked.push({ path, at: Date.now() });
      return { ok: true, json: async () => (path === "/api/auto-update" ? plan : status) } as Response;
    }),
  );
  updateLine.lost();
});

afterEach(() => {
  clearInterval(pings);
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const settle = async () => {
  for (let promise = 0; promise < 20; promise++) await Promise.resolve();
};
const wait = (ms: number) =>
  act(async () => {
    await settle();
    let passed = false;
    setTimeout(() => (passed = true), ms);
    while (!passed) {
      vi.advanceTimersToNextTimer();
      await settle();
    }
  });
const inView = (visible: boolean) => {
  vi.spyOn(document, "visibilityState", "get").mockReturnValue(visible ? "visible" : "hidden");
  document.dispatchEvent(new Event("visibilitychange"));
};
/** The footer of the Mac app: both questions, and the app's own restart. */
const footer = () => {
  const client = new QueryClient();
  const restart = vi.fn();
  renderHook(
    () => {
      const auto = useAutoUpdateStatus(true);
      const query = useQuery({ queryKey: ["update-status"], ...updateStatusPoll(true) });
      useUpdateLine(auto.refetch);
      useUpdateLine(query.refetch);
      useAskOnReturn();
      const facts = query.data as UpdateStatus | undefined;
      useDesktopCountdown(desktopRestartTarget(facts), facts !== undefined, facts?.app_idle !== false, restart);
    },
    {
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    },
  );
  return restart;
};
/** The stream is open: hz has said so, and pings. */
const lineUp = () => {
  act(() => updateLine.told());
  pings = setInterval(() => updateLine.heard(), 15_000);
};
const during = async (ms: number) => {
  await settle();
  asked = [];
  await wait(ms);
  return asked.length;
};

it.each([
  ["visible", true, 22],
  ["hidden", false, 12],
])("asks a handful of times in five quiet minutes while %s, not 300 times", async (_name, visible, most) => {
  inView(visible);
  footer();
  lineUp();
  await wait(60_000);
  const count = await during(5 * MINUTES);
  expect(count).toBeGreaterThanOrEqual(8); // it still looks by itself
  expect(count).toBeLessThanOrEqual(most);
});

it("asks every two seconds as before when hz never says anything on the stream", async () => {
  footer();
  updateLine.heard(); // an older hz pings as well
  await wait(4_000);
  expect(await during(MINUTES)).toBeGreaterThanOrEqual(58);
});

it("asks at once when hz says that something changed, and closely while it counts down or installs", async () => {
  footer();
  lineUp();
  await wait(45_000);
  asked = [];
  plan = { ...PLAN, phase: "countdown", seconds_left: 30 };
  act(() => updateLine.told());
  expect(asked.map((one) => one.path).sort()).toEqual(["/api/auto-update", "/api/update-status"]);
  await wait(500);
  const plans = () => asked.filter((one) => one.path === "/api/auto-update").length;
  asked = [];
  await wait(20_000);
  expect(plans()).toBeGreaterThanOrEqual(9);
  plan = { ...PLAN, phase: "applying" };
  await wait(4_000);
  asked = [];
  await wait(20_000);
  expect(plans()).toBeGreaterThanOrEqual(9);
  plan = PLAN;
  await wait(4_000);
  asked = [];
  await wait(20_000);
  expect(plans()).toBeLessThanOrEqual(1);
});

it("asks at once and closely when the line breaks, which is how a restart of hz begins", async () => {
  footer();
  lineUp();
  await wait(10_000);
  asked = [];
  clearInterval(pings);
  act(() => updateLine.lost());
  expect(asked).toHaveLength(2);
  expect(await during(20_000)).toBeGreaterThanOrEqual(18);
  lineUp();
  await wait(2_000);
  expect(await during(20_000)).toBeLessThanOrEqual(2);
});

it("does not trust a line that has fallen silent", async () => {
  footer();
  lineUp();
  clearInterval(pings); // a proxy or a lost network: the browser still believes in it
  await wait(75_000);
  expect(await during(20_000)).toBeGreaterThanOrEqual(18);
});

it.each([
  ["visible", true],
  ["hidden", false],
])("sees a countdown in time that began just after the line fell silent, while %s", async (_name, visible) => {
  inView(visible);
  footer();
  lineUp();
  await wait(45_000);
  act(() => updateLine.told()); // the last that came through; both questions are asked now, the next ones are far
  clearInterval(pings);
  await wait(1_000);
  const began = Date.now();
  plan = { ...PLAN, phase: "countdown", seconds_left: 30 };
  asked = [];
  await wait(30_000);
  const plans = asked.filter((one) => one.path === "/api/auto-update").map((one) => one.at - began);
  expect(plans[0]).toBeLessThanOrEqual(21_000); // nine of its thirty seconds are left
  expect(plans.length).toBeGreaterThanOrEqual(4); // and it is followed from there
  expect(plans.length).toBeLessThanOrEqual(7); // every two seconds, as without a line
});

it("does not call a line silent on which hz was once late", async () => {
  footer();
  act(() => updateLine.told());
  pings = setInterval(() => updateLine.heard(), 19_000); // a busy computer
  await wait(45_000);
  expect(await during(MINUTES)).toBeLessThanOrEqual(6);
});

it("asks at once when the window comes into view", async () => {
  inView(false);
  footer();
  lineUp();
  await wait(20_000);
  asked = [];
  act(() => inView(true));
  expect(asked).toHaveLength(2);
});

it("asks at once when the page or the computer wakes", async () => {
  footer();
  lineUp();
  await wait(10_000);
  asked = [];
  vi.setSystemTime(Date.now() + 8 * 60 * MINUTES);
  await wait(1_100);
  expect(asked.length).toBeGreaterThanOrEqual(2);
});

it("follows closely for two minutes after a person asked for something", async () => {
  footer();
  lineUp();
  await wait(10_000);
  act(() => updateLine.hurry());
  expect(await during(MINUTES)).toBeGreaterThanOrEqual(58);
  await wait(90_000);
  expect(await during(MINUTES)).toBeLessThanOrEqual(6);
});

it("follows an app that may restart now closely, and not one that hz holds for hours", async () => {
  status = { ...BEHIND, app_idle: false, desktop: { ...BEHIND.desktop, held: true } };
  footer();
  lineUp();
  await wait(5_000);
  expect(await during(MINUTES)).toBeLessThanOrEqual(6);
  status = { ...BEHIND, app_idle: false };
  act(() => updateLine.told());
  await wait(1_000);
  expect(await during(MINUTES)).toBeGreaterThanOrEqual(30);
});

it("restarts an unseen app that fell behind while the page slept in the next five seconds it is awake", async () => {
  inView(false);
  const restart = footer();
  lineUp();
  await wait(5_000);
  vi.setSystemTime(Date.now() + 55_000);
  [plan, status] = [{ ...PLAN, version: "0.9.99rc37" }, BEHIND]; // hz itself said so to a page that slept
  await wait(5_000);
  expect(restart).toHaveBeenCalledTimes(1);
});
