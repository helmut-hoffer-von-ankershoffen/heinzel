import { afterEach, expect, it, vi } from "vitest";
import { authorityEpoch } from "@/api/token";
import { mockApi } from "@/test/render";
import { handOver } from "./handOver";
import { flyingNow } from "./keptMessages";

const id = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const request = { request_id: "waits-1", message: "Call Ada", steers: true };
afterEach(() => vi.unstubAllGlobals());

it("gives hz nothing under another sign-in than the one it was written under", async () => {
  const { calls } = mockApi({ "/api/heinzel/chat": {} });
  expect(await handOver(id, request, authorityEpoch() - 1)).toEqual({ what: "lost" });
  expect(calls).toHaveLength(0);
});

it.each([
  [408, undefined, "lost"],
  [424, "away", "lost"],
  [502, undefined, "lost"],
  [504, undefined, "lost"],
  [409, "kept", "kept"],
  [503, undefined, "refused"],
  [400, undefined, "refused"],
])("takes only hz's own no for a no: %i %s is %s", async (status, code, what) => {
  mockApi({
    "/api/heinzel/chat": () => ({ status, body: { error: "It did not work", ...(code ? { code } : {}) } }),
    "/api/heinzel/chat-turn-state": () => ({ status: 404, body: { error: "Unknown message" } }),
  });
  const outcome = handOver(id, request, authorityEpoch());
  expect(flyingNow().has("waits-1")).toBe(true);
  expect(await outcome).toMatchObject({ what });
  expect(flyingNow().has("waits-1")).toBe(false);
});
