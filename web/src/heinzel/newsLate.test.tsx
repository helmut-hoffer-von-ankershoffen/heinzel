// hz can be slow to answer, and the news of a change are here before it: what they say is drawn at once.
import { type QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { SchemaSessionSnapshot } from "@/api/client";
import { useHeinzelSessions } from "@/api/queries";
import { queryClient } from "@/app/providers";
import { sessionOptions } from "@/chat/sessionQuery";
import { CostSection } from "@/heinzel/page/CostSection";
import { useProfile } from "@/heinzel/page/useProfile";
import { BLUE, changingHeinzel, RED } from "@/test/changingHeinzel";
import { sessionId } from "@/test/heinzelPage";
import { heinzelJobs } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { followHeinzels } from "./changed";

const GREEN = { ...RED, hat: "green" as const };
let client: QueryClient;
let stop = () => {};
beforeEach(() => {
  client = queryClient();
  stop = followHeinzels(client);
});
afterEach(() => {
  stop();
  vi.unstubAllGlobals();
});

let press: ReturnType<typeof useProfile>;
function Wardrobe({ own }: { own: SchemaSessionSnapshot }) {
  press = useProfile(own);
  return null;
}
function Shown() {
  const own = useQuery(sessionOptions(sessionId)).data;
  const row = useHeinzelSessions().data?.sessions?.[0];
  return (
    <>
      <p data-testid="shown">{`${own?.appearance?.hat} ${row?.appearance?.hat}`}</p>
      {own && <Wardrobe own={own} />}
    </>
  );
}
const page = (what = <Shown />) => render(<QueryClientProvider client={client}>{what}</QueryClientProvider>);
const shows = (hats: string) =>
  waitFor(() => expect(screen.getByTestId("shown")).toHaveTextContent(hats), { timeout: 400 });
const soon = (ms: number) => act(() => new Promise<void>((done) => setTimeout(done, ms)));

/** An hz that counts a press at once and answers it when it is let go. */
function late() {
  const hz = changingHeinzel();
  const profile = hz.answers["/api/heinzel/profile"] as (request: Request) => Promise<unknown>;
  const held: (() => void)[] = [];
  mockApi(
    {
      ...hz.answers,
      "/api/heinzel/profile": async (request: Request) => {
        const answer = await profile(request);
        await new Promise<void>((done) => held.push(done));
        return answer;
      },
    },
    hz.number,
  );
  return { hz, held };
}

/** How the answer to a press gets lost on the way, though hz has it. */
const LOST: [string, () => unknown][] = [
  ["nothing comes back", () => Promise.reject(new TypeError("Load failed"))],
  ["an error of a server comes back", () => ({ status: 503, body: { error: "lost acknowledgement" } })],
  ["something else on the way answers", () => ({ status: 503, body: { detail: "lost acknowledgement" } })],
];

it.each(LOST)("says nothing of a failure when hz has counted the press and %s", async (_how, lost) => {
  const hz = changingHeinzel();
  const profile = hz.answers["/api/heinzel/profile"] as (request: Request) => Promise<unknown>;
  let counted = false;
  mockApi(
    {
      ...hz.answers,
      "/api/heinzel/profile": async (request: Request) => {
        if (!counted) await profile(request);
        counted = true;
        return lost();
      },
    },
    hz.number,
  );
  page();
  await shows("red red");
  hz.tell("self");
  act(() => hz.stream()); // the stream is open
  act(() => press.change({ ...press.shown, appearance: BLUE }));
  await waitFor(() => expect(counted).toBe(true));
  await soon(50); // the news come after the lost answer
  expect(press.failed).toBeNull();
  act(() => hz.stream());
  await shows("blue blue");
  await waitFor(() => expect(press.state).toBe("saved"));
  expect(press.failed).toBeNull();
  expect(press.canUndo).toBe(true);
});

it.each(LOST)("asks hz itself in a window that has heard no news yet when %s", async (_how, lost) => {
  const hz = changingHeinzel();
  const profile = hz.answers["/api/heinzel/profile"] as (request: Request) => Promise<unknown>;
  const sent = new Set<string>();
  mockApi(
    {
      ...hz.answers,
      "/api/heinzel/profile": async (request: Request) => {
        const { request_id } = await request.clone().json();
        if (!sent.has(request_id)) await profile(request);
        sent.add(request_id);
        return lost();
      },
    },
    hz.number,
  );
  const failures: unknown[] = [];
  page();
  await shows("red red");
  act(() => press.change({ ...press.shown, appearance: BLUE }));
  await waitFor(() => {
    failures.push(press.failed);
    expect(press.state).toBe("saved");
  });
  expect(failures.filter(Boolean)).toEqual([]);
  expect(sent.size).toBe(1);
  await shows("blue blue");
});

it.each(LOST)("says that it was not saved when hz never counted it and %s", async (_how, lost) => {
  const hz = changingHeinzel();
  mockApi({ ...hz.answers, "/api/heinzel/profile": lost }, hz.number);
  page();
  await shows("red red");
  act(() => press.change({ ...press.shown, appearance: BLUE }));
  await waitFor(() => expect(press.failed).toMatch(/Not saved/), { timeout: 3000 });
  await shows("red red");
});

it("draws what another window changed while the answer to a press is still on its way", async () => {
  const { hz, held } = late();
  page();
  await shows("red red");
  act(() => press.change({ ...press.shown, appearance: BLUE }));
  await shows("blue blue");
  await waitFor(() => expect(held).toHaveLength(1));
  act(() => hz.stream()); // hz has counted it
  await shows("blue blue");
  hz.change({ appearance: GREEN });
  act(() => hz.stream());
  await shows("green green");
  act(() => held.splice(0).forEach((go) => void go()));
  await soon(50);
  await shows("green green"); // its late answer is from before
});

it("draws it also when both came in the same news", async () => {
  const { hz, held } = late();
  page();
  await shows("red red");
  act(() => press.change({ ...press.shown, appearance: BLUE }));
  await waitFor(() => expect(held).toHaveLength(1));
  hz.change({ appearance: GREEN });
  act(() => hz.stream());
  await shows("green green");
});

it("keeps the next press on top when the one before it was counted", async () => {
  const { hz, held } = late();
  page();
  await shows("red red");
  act(() => press.change({ ...press.shown, appearance: BLUE }));
  await waitFor(() => expect(held).toHaveLength(1));
  act(() => press.change({ ...press.shown, appearance: GREEN }));
  act(() => hz.stream());
  await soon(50);
  await shows("green green");
});

it("shows how it stands to a page whose first answers are from before a change", async () => {
  const hz = changingHeinzel();
  const { "/api/heinzel/session": session, "/api/heinzel/sessions": sessions } = hz.answers as Record<
    string,
    () => object
  >;
  /** Read at once and answered later, with the number of then. */
  const slow = (read?: () => object) => async () => {
    const [body, number] = [read?.() ?? {}, hz.number()];
    await new Promise((done) => setTimeout(done, 700));
    return new Response(JSON.stringify(body), {
      headers: { "Content-Type": "application/json", "X-Heinzel-News": String(number) },
    });
  };
  mockApi({ ...hz.answers, "/api/heinzel/session": slow(session), "/api/heinzel/sessions": slow(sessions) }, hz.number);
  page();
  await soon(100);
  hz.change({ appearance: BLUE });
  const detail = { news: hz.news(1000, ["self", "changes"]), since: 1000 };
  act(() => void window.dispatchEvent(new CustomEvent("hz:heinzels", { detail })));
  const old: string[] = [];
  const watch = setInterval(() => old.push(screen.getByTestId("shown").textContent ?? ""), 10);
  await soon(900);
  clearInterval(watch);
  await shows("blue blue");
  expect(old.filter((hats) => hats.includes("red"))).toEqual([]);
});

it("reads the end of an answer once more when the late answer to a press ended that read", async () => {
  const hz = changingHeinzel();
  const held: (() => void)[] = [];
  const { answers } = hz;
  let reads = 0;
  let slow = 0;
  const session = answers["/api/heinzel/session"] as () => object;
  const profile = answers["/api/heinzel/profile"] as (request: Request) => Promise<unknown>;
  mockApi(
    {
      ...hz.answers,
      "/api/heinzel/session": async () => {
        reads += 1;
        const body = session();
        await new Promise((done) => setTimeout(done, slow));
        return body;
      },
      "/api/heinzel/profile": async (request: Request) => {
        const [answer, number] = [await profile(request), hz.number()]; // the number is the one of its own change
        await new Promise<void>((done) => held.push(done));
        return new Response(JSON.stringify(answer), {
          headers: { "Content-Type": "application/json", "X-Heinzel-News": String(number) },
        });
      },
    },
    hz.number,
  );
  page();
  await shows("red red");
  act(() => press.change({ ...press.shown, appearance: BLUE }));
  await waitFor(() => expect(held).toHaveLength(1));
  act(() => hz.stream());
  await soon(50);
  const say = answers["/api/heinzel/chat"] as (request: Request) => Promise<unknown>;
  await say(new Request("http://hz/", { method: "POST", body: JSON.stringify({ request_id: "m9", message: "Hi" }) }));
  hz.does("idle");
  [reads, slow] = [0, 200];
  act(() => hz.stream());
  await waitFor(() => expect(reads).toBe(1));
  act(() => held.splice(0).forEach((go) => void go()));
  await waitFor(
    () => expect(client.getQueryData(sessionOptions(sessionId).queryKey)?.messages?.at(-1)?.id).toBe("m9"),
    { timeout: 2_000 },
  );
});

it("reads what it cost anew as soon as hz has written that down", async () => {
  let cost = 0.4;
  const row = () => ({ key: sessionId, name: "Helmi", runs: 1, cost_usd: cost, covered_usd: 0, unpriced: 0 });
  const hz = changingHeinzel();
  mockApi(
    {
      ...hz.answers,
      "/api/heinzel/jobs": heinzelJobs({ session_id: sessionId }),
      "/api/ai/usage": () => ({ breakdowns: { heinzel: [row()], job: [] } }),
    },
    hz.number,
  );
  page(<CostSection sessionId={sessionId} name="Helmi" />);
  expect(await screen.findByText(/about 40 cents/)).toBeVisible();
  cost = 0.9;
  hz.tell("cost");
  act(() => hz.stream());
  expect(await screen.findByText(/about 90 cents/, {}, { timeout: 500 })).toBeVisible();
});
