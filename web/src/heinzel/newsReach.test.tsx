// Where the news of one Heinzel reach what is said of it elsewhere, and what is read anew though nothing was told.
import { QueryClientProvider, QueryObserver } from "@tanstack/react-query";
import { act, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { isAsNewAs } from "@/api/numbers";
import { queryClient } from "@/app/providers";
import { followHeinzels } from "@/heinzel/changed";
import { type HeinzelChange, useUndoChange } from "@/heinzel/jobs/changes";
import { type HeinzelNews, takeNews } from "@/heinzel/news";
import { Tags } from "@/heinzel/page/Tags";
import { BLUE, RED } from "@/test/changingHeinzel";
import { renderPage, sessionId } from "@/test/heinzelPage";
import { mockApi } from "@/test/render";

const OTHER = "hz-0123456789abcdef0123456789abcdef";
const soon = (ms = 60) => new Promise((done) => setTimeout(done, ms));
const stops: (() => void)[] = [];
afterEach(() => {
  for (const stop of stops.splice(0)) stop();
  vi.unstubAllGlobals();
});
function page(answers: Record<string, unknown> = {}) {
  mockApi(answers, () => 1000);
  const client = queryClient();
  stops.push(followHeinzels(client));
  return client;
}
const row = (seq: number, name: string, appearance = RED) => ({
  ...{ session_id: OTHER, name, appearance, state: "awake", last_seq: seq, updated_at: "2026-03-04T06:25:00Z" },
  ...{ waiting_count: 0, mood: null, activity: "idle" },
});
const news = (number: number, now: object, parts: string[]) =>
  ({
    ...{ number, all: false, shared: [], gone: [] },
    heinzels: [
      {
        ...{ number, parts, now, asks: [], role: "", tags: [], profile_revision: number, presses: [] },
        intelligence: { level: "auto", provider: null, model: null },
      },
    ],
  }) as unknown as HeinzelNews;

const elsewhere = {
  topics: keys.heinzel.topics.one("garden", "", 20),
  notes: keys.heinzel.notes.graph,
  net: keys.heinzel.crewNet(null, null, ""),
  changes: keys.heinzel.changes(sessionId),
  messages: keys.heinzel.crewMessages(sessionId, 7, ""),
};
it.each([
  ["name", row(1001, "Falk"), Object.keys(elsewhere)],
  ["look", row(1001, "Otto", BLUE), ["topics"]], // the changes are of one who has nothing to do with it
])("another %s is read where others are told of it", async (_what, now, wanted) => {
  const client = page();
  client.setQueryData(keys.heinzel.sessions, { sessions: [row(900, "Otto")] });
  const reads: Record<string, number> = {};
  for (const [name, queryKey] of Object.entries(elsewhere)) {
    const queryFn = () => {
      reads[name] = (reads[name] ?? 0) + 1;
      const answer = { at: reads[name] };
      isAsNewAs(answer, reads[name] === 1 ? 1000 : 1001);
      return answer;
    };
    stops.push(new QueryObserver(client, { queryKey, queryFn }).subscribe(() => {}));
  }
  await soon();
  takeNews(client, news(1001, now, ["self"]), 1000);
  await soon(200);
  const again = Object.keys(elsewhere).filter((name) => reads[name] === 2);
  expect(again).toEqual(Object.keys(elsewhere).filter((name) => wanted.includes(name)));
});

it("a refused Undo brings the list anew though no news are missing", async () => {
  let reads = 0;
  const client = page({
    "/api/heinzel/changes": () => {
      reads += 1;
      return { session_id: sessionId, changes: [], offered: [], elsewhere: [], more: false };
    },
    "/api/heinzel/undo-change": () => ({ status: 400, body: { error: "Look again" } }),
  });
  const queryFn = () =>
    unwrap(api.GET("/heinzel/changes", { params: { query: { session_id: sessionId } } })) as Promise<object>;
  const shown = new QueryObserver(client, { queryKey: keys.heinzel.changes(sessionId), queryFn });
  stops.push(shown.subscribe(() => {}));
  await waitFor(() => expect(reads).toBe(1));
  takeNews(client, { number: 1000, all: false, heinzels: [], gone: [], shared: [] }, 0);
  const { result } = renderHook(() => useUndoChange(sessionId), {
    wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
  });
  act(() => result.current.mutate({ change_id: "c", undo: { also: [], result: [] } } as unknown as HeinzelChange));
  await waitFor(() => expect(result.current.isError).toBe(true));
  await waitFor(() => expect(reads).toBe(2));
});

it("shows new tags with the news, while the page they stand on is still being read", async () => {
  let reads = 0;
  mockApi(
    {
      "/api/heinzel/note": () => {
        reads += 1;
        return reads === 1
          ? { row: { mark: { strangers: false }, tags: ["garden"] }, sections: [], links_to: [] }
          : new Promise(() => {}); // hz has much to do
      },
    },
    () => 1000,
  );
  const { client } = renderPage(<Tags sessionId={OTHER} name="Otto" />);
  await screen.findByRole("button", { name: "#garden" });
  const told = news(1001, row(1001, "Otto"), ["self", "mind"]);
  for (const one of told.heinzels ?? []) one.tags = ["hedgehog"];
  act(() => takeNews(client, told, 1000));
  expect(await screen.findByRole("button", { name: "#hedgehog" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "#garden" })).toBeNull();
});
