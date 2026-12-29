// What stands in the chat of one Heinzel about another one: the row under an answer, the open card and what came of it.
// It follows that other one, whoever changed it and wherever, with nothing told about the chat's own Heinzel.
import { type QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { isAsNewAs } from "@/api/numbers";
import { queryClient } from "@/app/providers";
import { followHeinzels } from "@/heinzel/changed";
import { type HeinzelNews, takeNews } from "@/heinzel/news";
import { BLUE, RED } from "@/test/changingHeinzel";
import { posted, snapshot } from "@/test/heinzelPage";
import { ask, cardDone, heinzelJobs, lookChange, pip } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { JobAsks } from "./JobAsks";
import { TurnChanges } from "./TurnChanges";
import type { CardDone, HeinzelAsk } from "./types";

const anton = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAX";
const GREEN = { ...RED, hat: "green" as const };
type Now = { name: string; look: typeof RED; state: "awake" | "retired" };

/** hz with the chat of Pip, in which something stands about Anton; each change of him is told with a number. */
function hz(begins: Partial<Now> = {}, done: Partial<CardDone> | null = null) {
  let now: Now = { name: "Anton", look: RED, state: "awake", ...begins };
  let number = 1000;
  let undone = false;
  /** The card is about how he is, so its text is another one after each change. */
  const card = (): HeinzelAsk =>
    ask({
      digest: String(number).padStart(64, "0"),
      access: null,
      why: "",
      look: now.look,
      problem: now.state === "retired" ? `${now.name} is retired by now, so nothing would change.` : null,
      other: {
        session_id: anton,
        name: now.name,
        job: null,
        job_id: null,
        several: false,
        state: null,
        until: null,
        itself: { name: null, role: null, look: { ...now.look, shirt: "purple" }, was_look: now.look, looks: "" },
        job_is: null,
      } as HeinzelAsk["other"],
    });
  const change = () => lookChange({ change_id: "change-9", undone, undo: undone ? null : { also: [], result: [] } });
  const changes = (id: string | null) => ({
    session_id: id,
    changes: id === anton ? [change()] : [],
    offered: [],
    more: false,
    elsewhere:
      id === pip
        ? [
            {
              turn_id: "turn-1",
              session_id: anton,
              name: now.name,
              look: now.look,
              did: "changed",
              retired: now.state === "retired",
              changes: ["change-9"],
            },
          ]
        : [],
  });
  /** What the stream says; `number` 0 is the answer of a press. */
  const news = (upTo = number) =>
    ({
      number: upTo,
      all: false,
      shared: [],
      heinzels: [
        {
          number,
          parts: ["self", "changes"],
          asks: [],
          role: "",
          tags: [],
          profile_revision: number,
          intelligence: { level: "auto", provider: null, model: null },
          now: {
            ...snapshot,
            session_id: anton,
            name: now.name,
            appearance: now.look,
            state: now.state,
            last_seq: number,
          },
        },
      ],
    }) as unknown as HeinzelNews;
  const become = (next: Partial<Now>) => {
    now = { ...now, ...next };
    number += 1;
  };
  const { calls } = mockApi(
    {
      "/api/heinzel/jobs": () =>
        done
          ? heinzelJobs({ done: [cardDone({ session_id: anton, stands: number > 1000 ? "changed" : "so", ...done })] })
          : heinzelJobs({ asks: [card()] }),
      "/api/heinzel/changes": (request: Request) => changes(new URL(request.url).searchParams.get("session_id")),
      "/api/heinzel/news": () => news(),
      "/api/heinzel/undo-change": () => {
        undone = true;
        become({ look: RED });
        return { ...changes(anton), news: news(0) };
      },
      "/api/heinzel/answer-ask": async (request: Request) => {
        const { digest } = (await request.clone().json()) as { digest: string };
        if (digest === card().digest) return { ...heinzelJobs(), created: null, changed: null, news: null };
        return { status: 400, body: { error: "This is not the text you saw" } };
      },
    },
    () => number,
  );
  return { calls, become, news };
}

let client: QueryClient;
let stop = () => {};
beforeEach(() => {
  sessionStorage.clear();
  sessionStorage.setItem("hz.token", "test-token");
  client = queryClient();
  stop = followHeinzels(client);
});
afterEach(() => {
  stop();
  vi.unstubAllGlobals();
});
const open = (what: React.ReactNode) =>
  render(
    <MemoryRouter>
      <QueryClientProvider client={client}>{what}</QueryClientProvider>
    </MemoryRouter>,
  );
const row = <TurnChanges sessionId={pip} turnId="turn-1" />;
const cards = <JobAsks sessionId={pip} name="Pip" look={{}} />;
const hats = (of: Element | null) =>
  [...(of?.querySelectorAll("svg[data-hat]") ?? [])].map((one) => one.getAttribute("data-hat"));
const SOON = { timeout: 900 };

it("shows the new face and the new name in the row under an answer", async () => {
  const { become, news } = hz();
  const { container } = open(row);
  expect(await screen.findByText("Anton")).toBeVisible();
  act(() => takeNews(client, news(), 1000));
  become({ look: GREEN, name: "Falk" });
  act(() => takeNews(client, news(), 1000));
  // At once, before anything was read.
  expect(hats(container)).toEqual(["green"]);
  expect(screen.getByText("Falk")).toBeVisible();
  become({ state: "retired" });
  act(() => takeNews(client, news(), 1001));
  expect(await screen.findByText("Falk is retired", {}, SOON)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Open Falk" })).toBeNull();
});

it("reads the row anew too, for a change of it can be taken back elsewhere", async () => {
  const { calls, become, news } = hz();
  open(row);
  await screen.findByText("Anton");
  const reads = () => calls.filter(({ url }) => url.includes("/changes") && url.includes(pip)).length;
  const before = reads();
  become({ look: GREEN });
  act(() => takeNews(client, news(), 1000));
  await waitFor(() => expect(reads()).toBe(before + 1), SOON);
});

it("takes the face back with the Undo that stands beside it", async () => {
  hz({ look: BLUE });
  const { container } = open(row);
  await userEvent.click(await screen.findByRole("button", { name: /^Undo: / }));
  expect(await screen.findByText("Undone")).toBeVisible();
  await waitFor(() => expect(hats(container)).toEqual(["red"]), SOON);
});

it("shows how the other one is today on an open card, and that it is retired by now", async () => {
  const { become, news } = hz();
  open(cards);
  const card = await screen.findByRole("region", { name: "Change Anton?" });
  const figure = (name: string) => within(card).getByText(name).closest("figure");
  become({ look: GREEN });
  act(() => takeNews(client, news(), 1000));
  expect(hats(figure("Today"))).toEqual(["green"]);
  await waitFor(() => expect(hats(figure("After a yes"))).toEqual(["green"]), SOON); // only its shirt would change
  become({ state: "retired" });
  act(() => takeNews(client, news(), 1001));
  expect(await screen.findByText("Anton is retired by now, so nothing would change.", {}, SOON)).toBeVisible();
});

it("reads the card anew after a refused press though all news have come, and the next press counts", async () => {
  const { calls, become, news } = hz();
  open(cards);
  const yes = await screen.findByRole("button", { name: "Change Anton" });
  become({ look: GREEN });
  isAsNewAs(client.getQueryData(["heinzel", "jobs", pip]), 1001); // so no news say that this old text is old
  act(() => takeNews(client, news(), 1000));
  await userEvent.click(yes);
  await waitFor(() => expect(posted(calls, "/heinzel/answer-ask")).toHaveLength(1));
  expect(await screen.findByText(/^This question has changed\./, {}, SOON)).toBeVisible();
  await waitFor(() => expect(screen.getByRole("button", { name: "Change Anton" })).toBeEnabled(), { timeout: 3000 });
  await userEvent.click(screen.getByRole("button", { name: "Change Anton" }));
  await waitFor(() => expect(posted(calls, "/heinzel/answer-ask")).toHaveLength(2));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
});

it("says of a card's result at once that it was changed again since", async () => {
  const { become, news } = hz({}, { name: "Anton", look: BLUE, turn_id: null, changes: [lookChange()] });
  open(cards);
  await waitFor(() => expect(client.getQueryData(["heinzel", "jobs", pip])).toBeDefined());
  become({ look: GREEN });
  act(() => takeNews(client, news(), 1000));
  await waitFor(
    () => expect(client.getQueryData<{ done: CardDone[] }>(["heinzel", "jobs", pip])?.done[0]?.stands).toBe("changed"),
    SOON,
  );
});
