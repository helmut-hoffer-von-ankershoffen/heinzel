// 24 December (bead heinzel-management-9iq5n): hz came back from its update as a new process that didn't know the
// session of the open Mac app. Behind a dark screen the page asks for nothing but updates, so these two questions have
// to move it to its device key; until then it never heard that the app was old.
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { sessionToken } from "@/api/token";
import { useAutoUpdateStatus } from "./autoUpdateApi";
import { readUpdateStatus } from "./controller";
import { updateStatusPoll } from "./statusQuery";

const STATUS = { current: "0.9.99rc55", desktop: { version: "0.9.99rc52", variant: "native", behind: true } };
let known: string;
let asked: { path: string; key: string | null }[];

beforeEach(() => {
  sessionStorage.setItem("hz.token", "session-before-the-restart");
  localStorage.setItem("hz.device", "hzd_this-app");
  vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", clientOS: "macOS", workspaces: {} });
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
  known = "hzd_this-app";
  asked = [];
  vi.stubGlobal("fetch", async (request: Request) => {
    const key = request.headers.get("Authorization")?.replace("Bearer ", "") ?? null;
    const path = new URL(request.url).pathname;
    asked.push({ path, key });
    if (key !== known) return Response.json({ error: "Sign in again." }, { status: 401 });
    return Response.json(path === "/api/update-status" ? STATUS : { enabled: true, phase: "idle" });
  });
});

afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const page = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>
);

it("hears that the app is old although hz no longer knows the page's session", async () => {
  const { result } = renderHook(() => useQuery({ queryKey: ["status"], ...updateStatusPoll(true) }), { wrapper: page });
  await waitFor(() => expect(result.current.data?.desktop?.behind).toBe(true));
  expect(sessionToken()).toBeNull();
});

it("hears of the plan the same way", async () => {
  const { result } = renderHook(() => useAutoUpdateStatus(), { wrapper: page });
  await waitFor(() => expect(result.current.data?.enabled).toBe(true));
  expect(sessionToken()).toBeNull();
});

it("keeps a session hz knows, and one no other key can stand in for", async () => {
  known = "session-before-the-restart";
  await readUpdateStatus(new AbortController().signal);
  expect(sessionToken()).toBe("session-before-the-restart");
  known = "another";
  localStorage.clear();
  await expect(readUpdateStatus(new AbortController().signal)).rejects.toThrow("401");
  expect(sessionToken()).toBe("session-before-the-restart");
  expect(asked.filter(({ path }) => path === "/api/lifecycle")).toEqual([]);
});
