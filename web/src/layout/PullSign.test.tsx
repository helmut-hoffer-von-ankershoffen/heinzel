import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { PageReads } from "@/lib/pageReads";
import { POINT, SLOP, signAt } from "@/lib/pullToRefresh";
import { LEAST_MS, readAgain } from "@/lib/readAgain";
import { PullSign, WORDS_MS } from "./PullSign";

let client: QueryClient;
let read: ReturnType<typeof vi.fn<() => Promise<string>>>;

function List() {
  return <p>{useQuery({ queryKey: ["list"], queryFn: read }).data}</p>;
}
function Page({ alone }: { alone: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const page = useRef<HTMLElement>(null);
  return (
    <QueryClientProvider client={client}>
      <PullSign page={page} box={box} alone={alone} />
      <div ref={box}>
        <main ref={page}>
          <PageReads>
            <List />
          </PageReads>
        </main>
      </div>
    </QueryClientProvider>
  );
}

function finger(type: string, y?: number) {
  const target = screen.getByRole("main");
  const event = new Event(type, { bubbles: true });
  Object.defineProperty(event, "touches", { value: y === undefined ? [] : [{ clientX: 100, clientY: y }] });
  act(() => void target.dispatchEvent(event));
}
const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const sign = () => document.querySelector("[data-pull-sign] .group") as HTMLElement;
const words = () => screen.getByRole("status").textContent;

async function show(alone = true) {
  render(<Page alone={alone} />);
  await pass(0);
  read.mockClear();
}

beforeEach(() => {
  vi.useFakeTimers();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  read = vi.fn(async () => "Answer");
});
afterEach(() => {
  client.clear();
  vi.useRealTimers();
});

it("follows the finger, shows when letting go refreshes, turns, says so and goes", async () => {
  await show();
  expect(sign().style.transform).toBe("");
  finger("touchstart", 100);
  finger("touchmove", 100 + SLOP + 50);
  expect(sign().style.transform).toBe(`translateY(${signAt(50).toFixed(1)}px)`);
  expect(sign()).not.toHaveAttribute("data-ready");
  finger("touchmove", 100 + SLOP + POINT);
  expect(sign()).toHaveAttribute("data-ready");
  expect(read).not.toHaveBeenCalled();
  finger("touchend");
  await pass(0);
  expect(read).toHaveBeenCalledTimes(1);
  expect(words()).toBe("Reading again");
  expect(sign().querySelector(".lucide-refresh-cw")).toHaveClass("motion-safe:animate-spin");
  expect(sign().style.transform).toBe(`translateY(${signAt(POINT).toFixed(1)}px)`);
  await pass(LEAST_MS);
  expect(words()).toBe("Up to date");
  expect(sign().style.transform).toBe("");
  expect(sign()).not.toHaveAttribute("data-ready");
  await pass(WORDS_MS);
  expect(words()).toBe("");
});

it("goes back and reads nothing when the finger lets go early", async () => {
  await show();
  finger("touchstart", 100);
  finger("touchmove", 150);
  finger("touchend");
  await pass(LEAST_MS);
  expect(sign().style.transform).toBe("");
  expect(read).not.toHaveBeenCalled();
  expect(words()).toBe("");
});

it("starts nothing with a second pull while it reads", async () => {
  await show();
  read.mockImplementation(() => new Promise((done) => setTimeout(done, 2000, "Late")));
  for (let i = 0; i < 2; i += 1) {
    finger("touchstart", 100);
    finger("touchmove", 400);
    finger("touchend");
    await pass(100);
  }
  await pass(2000);
  expect(read).toHaveBeenCalledTimes(1);
});

it("says in one line for all what could not be read, and what was there stays", async () => {
  await show();
  read.mockRejectedValue(new Error("no"));
  finger("touchstart", 100);
  finger("touchmove", 400);
  finger("touchend");
  await pass(LEAST_MS);
  expect(words()).toBe("This could not be read again.");
  expect(screen.getByRole("status")).not.toHaveClass("sr-only");
  expect(screen.getByText("Answer")).toBeInTheDocument();
  await pass(WORDS_MS);
  expect(words()).toBe("");
});

it.each([true, false])("stands for a Refresh from the menu only without a turning button (%s)", async (alone) => {
  await show(alone);
  act(() => void readAgain(client, "menu"));
  await pass(0);
  expect(sign().hasAttribute("data-ready")).toBe(alone);
  expect(words()).toBe("Reading again");
  await pass(LEAST_MS);
  expect(sign().style.transform).toBe("");
});
