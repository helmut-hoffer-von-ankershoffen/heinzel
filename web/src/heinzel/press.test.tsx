// The one way for a choice: at once on the screen, one call after the other, only the newest waits, the last one counts.
import { type QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { expect, it, vi } from "vitest";
import { ApiError } from "@/api/client";
import { layOver, takeIn } from "@/api/overlay";
import { queryClient } from "@/app/providers";
import { reasonOf, usePress } from "./press";

const KEY = ["heinzel", "press-test", "one"];
type Thing = { hat: string; shirt: string };
type Choice = Partial<Thing>;

/** An hz that answers when it is told to, and a page with one switch. */
function page(part: string | ((choice: Choice) => string) = "look") {
  const client = queryClient();
  const hz: Thing = { hat: "red", shirt: "teal" };
  client.setQueryData(KEY, { ...hz });
  const calls: { choice: Choice; answer: () => Promise<void>; refuse: (why: Error) => Promise<void> }[] = [];
  const send = (choice: Choice) =>
    new Promise<Thing>((resolve, reject) => {
      calls.push({
        choice,
        answer: () => act(async () => resolve({ ...Object.assign(hz, choice) })),
        refuse: (why) => act(async () => reject(why)),
      });
    });
  const { result } = renderHook(
    () =>
      usePress<Thing, Choice>("hz-one", part, {
        send,
        shows: (choice) => layOver<Thing>(client, KEY, (now) => ({ ...now, ...choice })),
        takes: (now) => takeIn(client, KEY, now),
      }),
    {
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    },
  );
  const press = (choice: Choice) => act(async () => result.current.mutate(choice));
  return { client, hz, calls, press, result };
}
const shown = (client: QueryClient) => client.getQueryData<Thing>(KEY);

it("shows each press at once, and sends the first and the last of ten", async () => {
  const { client, hz, calls, press, result } = page();
  for (let hat = 0; hat < 10; hat += 1) {
    await press({ hat: `hat ${hat}` });
    expect(shown(client)?.hat).toBe(`hat ${hat}`);
  }
  expect(calls.map(({ choice }) => choice.hat)).toEqual(["hat 0"]);
  await calls[0]?.answer();
  expect(shown(client)?.hat).toBe("hat 9");
  expect(calls.map(({ choice }) => choice.hat)).toEqual(["hat 0", "hat 9"]);
  await calls[1]?.answer();
  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  expect([hz.hat, shown(client)?.hat]).toEqual(["hat 9", "hat 9"]);
});

it("keeps what waits about another part, and sends the last press of all last", async () => {
  const { hz, calls, press } = page((choice) => Object.keys(choice).join(" "));
  await press({ hat: "blue" });
  await press({ hat: "green" });
  await press({ hat: "grey", shirt: "rose" });
  await press({ hat: "purple" });
  for (const at of [0, 1, 2]) await calls[at]?.answer();
  expect(calls.map(({ choice }) => choice)).toEqual([
    { hat: "blue" },
    { hat: "grey", shirt: "rose" },
    { hat: "purple" },
  ]);
  expect(hz).toEqual({ hat: "purple", shirt: "rose" });
});

it("does not let a read from before the press bring back what stood then", async () => {
  const { client, calls, press } = page();
  await press({ hat: "blue" });
  // One that hz answered before it had the press, and that comes only now; and another one after the answer.
  let late = (_: Thing) => {};
  await act(async () => client.setQueryData(KEY, { hat: "red", shirt: "rose" }));
  expect(shown(client)).toEqual({ hat: "blue", shirt: "rose" });
  const read = client.fetchQuery({ queryKey: KEY, queryFn: () => new Promise<Thing>((go) => (late = go)) });
  read.catch(() => undefined);
  await calls[0]?.answer();
  await act(async () => late({ hat: "red", shirt: "teal" }));
  expect(shown(client)?.hat).toBe("blue");
});

it("shows what stands again when hz refuses, says why, and goes on with the next press", async () => {
  const { client, calls, press, result } = page();
  await press({ hat: "blue" });
  await calls[0]?.refuse(new ApiError(400, "There is no such hat"));
  await waitFor(() => expect(result.current.isError).toBe(true));
  expect(shown(client)?.hat).toBe("red");
  expect(reasonOf(result.current.error)).toBe("There is no such hat.");
  expect(reasonOf(new TypeError("Failed to fetch"))).toBe("That did not go through. Try again.");
  await press({ hat: "green" });
  await calls[1]?.answer();
  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  expect(shown(client)?.hat).toBe("green");
});

it("calls itself slow after a second without an answer, and not before", async () => {
  vi.useFakeTimers();
  try {
    const { calls, press, result } = page();
    await press({ hat: "blue" });
    await act(() => vi.advanceTimersByTimeAsync(900));
    expect(result.current.slow).toBe(false);
    await act(() => vi.advanceTimersByTimeAsync(200));
    expect(result.current.slow).toBe(true);
    await calls[0]?.answer();
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(result.current.slow).toBe(false);
  } finally {
    vi.useRealTimers();
  }
});
