// Every kind of card that waits for the person is brought into view once it is there, however late hz tells of it.
import { render, waitFor } from "@testing-library/react";
import { useRef } from "react";
import { beforeEach, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { dataRights } from "@/test/dataRights";
import { sessionId } from "@/test/heinzelPage";
import { mockApi } from "@/test/render";
import { useCardInView } from "./useCardInView";

const view = vi.hoisted(() => ({ arrived: vi.fn(), offer: vi.fn(), stop: vi.fn() }));
vi.mock("@/lib/cardInView", () => ({ cardInView: () => view }));
beforeEach(() => {
  view.arrived.mockClear();
  sessionStorage.setItem("hz.token", "test-token");
});

function Chat({ newest }: { newest: string }) {
  const list = useRef<HTMLDivElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const { cards } = useCardInView(sessionId, list, end, newest);
  return (
    <div ref={list}>
      <div ref={end} />
      <div ref={cards} />
    </div>
  );
}
const at = (newest: string) => (
  <Providers client={client}>
    <Chat newest={newest} />
  </Providers>
);
let client = queryClient();
const search = { kind: "search", id: "search-1", words: "x", goes_to: "Anthropic", asked_at: "2026-03-04T19:00:00Z" };

it.each([
  ["a search", { "/api/heinzel/web-searches": { session_id: sessionId, question: search, turns: [] } }],
  [
    "an action",
    {
      "/api/system/runner/chat/heinzel-actions": [
        {
          id: "c1",
          personal_session_id: sessionId,
          context: { kind: "heinzel" },
          actions: [{ id: "a1", status: "pending" }],
        },
      ],
    },
  ],
])("brings %s into view", async (_, waiting) => {
  client = queryClient();
  const { calls } = mockApi({
    ...dataRights(sessionId),
    "/api/heinzel/web-searches": { session_id: sessionId, question: null, turns: [] },
    "/api/system/runner/chat/heinzel-actions": [],
    ...waiting,
  });
  render(at("1"));
  await waitFor(() => expect(view.arrived).toHaveBeenCalledTimes(1));
  expect(calls.length).toBeGreaterThan(0);
});

it("brings a search into view again after the next answer", async () => {
  client = queryClient();
  mockApi({
    ...dataRights(sessionId),
    "/api/heinzel/web-searches": { session_id: sessionId, question: search, turns: [] },
    "/api/system/runner/chat/heinzel-actions": [],
  });
  const { rerender } = render(at("1"));
  await waitFor(() => expect(view.arrived).toHaveBeenCalledTimes(1));
  rerender(at("2"));
  await waitFor(() => expect(view.arrived).toHaveBeenCalledTimes(2));
});
