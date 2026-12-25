import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useSetSetting } from "@/api/queries";
import { Providers, queryClient } from "@/app/providers";
import { mockApi } from "@/test/render";
import { useToday } from "./today";

const PROFILE = { name: "profile", status: "degraded" };
const OTHERS = [
  { name: "disk", status: "degraded" },
  { name: "jobs", status: "degraded" },
];
const report = (checks: object[], title: string) => ({
  status: checks.length ? "degraded" : "up",
  checks: { org: checks },
  headline: checks.length ? { title, detail: "Doctor shows what it found.", calm: false } : null,
});
/** The notice of the hourly look: it names all three, so it stays until the last of them is up. */
const NOTICE = {
  id: "n1",
  kind: "doctor",
  title: "Your profile isn't complete",
  body: "Finish it under Profile. 2 more in Doctor.",
  route: "/doctor",
  key: "doctor:degraded:org: disk|org: jobs|org: profile",
  at: new Date().toISOString(),
};

describe("The Doctor card on Today", () => {
  let doctor: unknown;
  let looks = 0;
  let profile: unknown;
  beforeEach(() => {
    sessionStorage.setItem("hz.token", "test-token");
    looks = 0;
    profile = { complete: true, missing: [] };
    doctor = report([PROFILE, ...OTHERS], "Your profile isn't complete");
    mockApi({
      "/api/system/doctor": () => {
        looks += 1;
        return doctor;
      },
      "/api/system/daemon/jobs": [],
      "/api/org/show": () => profile,
      "/api/system/config/show": { files: [], settings: [] },
      "/api/system/config/set": "/config.toml",
      "/api/system/notify/list": { notices: [NOTICE], waiting: 0, native: "" },
    });
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    localStorage.clear();
  });
  const show = () => {
    const client = queryClient();
    const wrapper = ({ children }: { children: ReactNode }) => <Providers client={client}>{children}</Providers>;
    return renderHook(() => ({ today: useToday(), save: useSetSetting() }), { wrapper });
  };

  it("leaves out a check once hz saved what it asked for, though the others and the notice stay", async () => {
    const { result } = show();
    const titles = () => result.current.today.cards.map((card) => card.title);
    await waitFor(() => expect(titles()).toEqual(["Your profile isn't complete"]));
    expect(result.current.today.cards[0]?.id).toMatch(/^doctor:/);
    doctor = report(OTHERS, "The disk is almost full");
    act(() => result.current.save.mutate({ key: "org.role", value: "engineer" }));
    await waitFor(() => expect(titles()).toEqual(["The disk is almost full"]));
    doctor = report([], "");
    act(() => result.current.save.mutate({ key: "org.role", value: "designer" }));
    await waitFor(() => expect(titles()).toEqual([]));
  });

  it("looks again within a minute for what was solved elsewhere", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    profile = { complete: false, missing: ["org.role"] };
    const { result } = show();
    await waitFor(() => expect(result.current.today.cards).toHaveLength(2)); // Doctor's, and "Finish your profile"
    const before = looks;
    doctor = report([], "");
    profile = { complete: true, missing: [] };
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(looks).toBeGreaterThan(before);
    await waitFor(() => expect(result.current.today.cards).toEqual([]));
  });

  it("falls back to the notice while the doctor gives no report", async () => {
    doctor = { status: 503, body: { error: "busy" } };
    const { result } = show();
    await waitFor(() => expect(result.current.today.cards.map((card) => card.id)).toEqual(["event:n1"]));
  });
});
