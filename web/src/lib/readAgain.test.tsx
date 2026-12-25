import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { AFRESH, afresh } from "@/api/afresh";
import { PageReads } from "./pageReads";
import { LEAST_MS, MOST_MS, readAgain, useRound } from "./readAgain";
import { HEARTBEAT } from "./refreshFeedback";

let client: QueryClient;
let asked: string[];
let headers: Record<string, Record<string, string>>;
let answer: (name: string) => Promise<string>;

function Reads({ name, enabled = true, heartbeat = false }: { name: string; enabled?: boolean; heartbeat?: boolean }) {
  const { data } = useQuery({
    queryKey: [name],
    enabled,
    queryFn: () => {
      asked.push(name);
      headers[name] = afresh();
      return answer(name);
    },
    ...(heartbeat ? { meta: HEARTBEAT } : {}),
  });
  return <p>{data}</p>;
}
const Stage = () => <output>{useRound().stage}</output>;
const stage = () => screen.getByRole("status").textContent;
const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

async function show(page: ReactNode, around: ReactNode = null) {
  render(
    <QueryClientProvider client={client}>
      <Stage />
      {around}
      <PageReads>{page}</PageReads>
    </QueryClientProvider>,
  );
  await pass(0);
  asked = [];
}

beforeEach(() => {
  vi.useFakeTimers();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  [asked, headers] = [[], {}];
  answer = async (name) => `${name}, new`;
});
afterEach(() => {
  client.clear();
  vi.useRealTimers();
});

it("reads what the page shows once, and nothing around it", async () => {
  await show(
    <>
      <Reads name="list" />
      <Reads name="shared" />
      <Reads name="later" enabled={false} />
      <Reads name="beat" heartbeat />
      <Reads name="view-factory" />
    </>,
    <>
      <Reads name="chat" />
      <Reads name="shared" />
    </>,
  );
  void readAgain(client, "pull");
  await pass(LEAST_MS);
  expect(asked.sort()).toEqual(["list", "shared"]);
  expect(stage()).toBe("new");
});

it("reads everything on the screen from the menu, as Refresh always did", async () => {
  await show(<Reads name="list" />, <Reads name="chat" />);
  client.setQueryData(["another page"], "old");
  void readAgain(client, "menu");
  await pass(LEAST_MS);
  expect(asked.sort()).toEqual(["chat", "list"]);
  expect(client.getQueryState(["another page"])?.isInvalidated).toBe(true);
});

it("asks for new answers while it runs, and for ordinary ones after it", async () => {
  await show(<Reads name="list" />);
  expect(afresh()).toEqual({});
  void readAgain(client, "pull");
  await pass(LEAST_MS);
  expect(headers.list).toEqual({ [AFRESH]: "1" });
  expect(afresh()).toEqual({});
});

it("runs one round at a time", async () => {
  answer = (name) => new Promise((done) => setTimeout(done, 1000, name));
  await show(<Reads name="list" />);
  await pass(1000);
  void readAgain(client, "pull");
  await pass(100);
  void readAgain(client, "pull");
  void readAgain(client, "menu");
  await pass(1000);
  expect(asked).toEqual(["list"]);
  expect(stage()).toBe("new");
  void readAgain(client, "pull");
  await pass(1000);
  expect(asked).toEqual(["list", "list"]);
});

it("begins anew for somebody who asks again right after a read that failed at once", async () => {
  await show(<Reads name="list" />);
  answer = () => Promise.reject(new Error("no"));
  void readAgain(client, "pull");
  await pass(50);
  answer = async () => "list, newer";
  void readAgain(client, "pull");
  await pass(LEAST_MS - 50);
  expect(asked).toEqual(["list", "list"]);
  expect(stage()).toBe("reading"); // the first round's end no longer counts
  await pass(50);
  expect(stage()).toBe("new");
});

it("shows itself for a moment even when the answers are there at once", async () => {
  await show(<Reads name="list" />);
  void readAgain(client, "pull");
  await pass(LEAST_MS - 1);
  expect(stage()).toBe("reading");
  await pass(1);
  expect(stage()).toBe("new");
});

it("goes after ten seconds and lets the reading go on behind it", async () => {
  await show(<Reads name="list" />);
  answer = (name) => new Promise((done) => setTimeout(done, MOST_MS + 5000, `${name}, late`));
  void readAgain(client, "pull");
  await pass(MOST_MS - 1);
  expect(stage()).toBe("reading");
  await pass(1);
  expect(stage()).toBe("slow");
  expect(afresh()).toEqual({});
  await pass(5001);
  expect(screen.getByText("list, late")).toBeInTheDocument();
});

it("says that a part could not be read, and keeps what was there", async () => {
  await show(
    <>
      <Reads name="list" />
      <Reads name="numbers" />
    </>,
  );
  answer = async (name) => (name === "list" ? Promise.reject(new Error("no")) : `${name}, newer`);
  void readAgain(client, "pull");
  await pass(LEAST_MS);
  expect(stage()).toBe("part");
  expect(screen.getByText("list, new")).toBeInTheDocument();
  expect(screen.getByText("numbers, newer")).toBeInTheDocument();
  answer = () => Promise.reject(new Error("no"));
  void readAgain(client, "pull");
  await pass(LEAST_MS);
  expect(stage()).toBe("none");
});
