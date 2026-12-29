// What waits on Today: only the Heinzels that wait are read, and an answered card keeps its line.
import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { proposal } from "@/test/chat";
import { renderPage, snapshot } from "@/test/heinzelPage";
import { ask, cardDone, heinzelJobs, pip } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { useWaitingAsks, WaitingAsks } from "./WaitingAsks";

const session = (id: string, name: string, waiting: number, state = "awake") => ({
  session_id: id,
  name,
  state,
  waiting_count: waiting,
  appearance: null,
});

afterEach(() => vi.restoreAllMocks());

function Today() {
  const waiting = useWaitingAsks();
  return (
    <>
      <WaitingAsks {...waiting} />
      <output>{waiting.open}</output>
    </>
  );
}

it("shows the cards of those that wait and leaves the others alone", async () => {
  let now = heinzelJobs({ asks: [ask()] });
  const { calls } = mockApi({
    "/api/heinzel/sessions": () => ({
      sessions: [
        session(pip, "Pip", now.asks.length),
        session("hz-quiet", "Mo", 0),
        session("hz-gone", "Ada", 1, "retired"),
      ],
    }),
    "/api/system/runner/chat/heinzel-actions": [],
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/answer-ask": () => {
      now = heinzelJobs({ done: [cardDone({ about: "access", says: "it may use this in its jobs" })] });
      return now;
    },
  });
  renderPage(<Today />);
  expect(await screen.findByRole("region", { name: "Pip asks for more access" })).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("1");
  expect(screen.getByRole("heading", { name: "Waiting for your answer" })).toBeInTheDocument();
  const read = calls.filter((call) => new URL(call.url).pathname === "/api/heinzel/jobs");
  expect(new Set(read.map((call) => new URL(call.url).searchParams.get("session_id")))).toEqual(new Set([pip]));
  await userEvent.click(screen.getByRole("button", { name: "Allow" }));
  expect(await screen.findByText("Saved: it may use this in its jobs.")).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByRole("button", { name: "Allow" })).not.toBeInTheDocument());
  // Nothing waits any more: the line says what came of it, and no heading says that something does.
  expect(screen.queryByRole("heading", { name: "Waiting for your answer" })).not.toBeInTheDocument();
});

it("takes a press back at once, although cards that moved up take none for a moment", async () => {
  const anton = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAX";
  const about = { session_id: anton, name: "Anton", job: null, job_id: null, several: false, state: "retire" };
  const retired = cardDone({ session_id: anton, name: "Anton", did: "retired", says: "" });
  let now = heinzelJobs({ asks: [ask({ access: null, other: about } as Parameters<typeof ask>[0])] });
  const { calls } = mockApi({
    "/api/heinzel/sessions": () => ({ sessions: [session(pip, "Pip", now.asks.length)] }),
    "/api/system/runner/chat/heinzel-actions": [],
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/answer-ask": () => {
      now = heinzelJobs({ done: [retired] });
      return now;
    },
    "/api/heinzel/restore": () => {
      now = heinzelJobs({ done: [{ ...retired, stands: "undone" }] });
      return { ...snapshot, session_id: anton, name: "Anton" };
    },
  });
  vi.spyOn(performance, "now").mockReturnValue(5_000); // no time goes by after the press
  renderPage(<Today />);
  await userEvent.click(await screen.findByRole("button", { name: "Retire Anton" }));
  await screen.findByRole("region", { name: "Anton is retired" });
  await waitFor(() => expect(screen.queryByRole("button", { name: "Retire Anton" })).not.toBeInTheDocument());
  await userEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(await screen.findByRole("region", { name: "Anton is back" })).toBeVisible();
  expect(calls.filter((call) => new URL(call.url).pathname === "/api/heinzel/restore")).toHaveLength(1);
});

it("shows a text that waits in the same list, and says what came of it", async () => {
  const letter = { whom: ["emma@example.com"], subject: "Re: Tea", text: "Yes, at four.", leaves: "Now.", more: [] };
  let status = "pending";
  const chat = () => ({
    id: "0123456789abcdef",
    personal_session_id: pip,
    context: { kind: "heinzel", ref: pip },
    actions: [{ ...proposal, id: "a1", module: "mail", operation: "post-answer", status, letter }],
    messages: [],
  });
  mockApi({
    "/api/heinzel/sessions": () => ({ sessions: [session(pip, "Pip", status === "pending" ? 1 : 0)] }),
    "/api/heinzel/jobs": heinzelJobs({}),
    "/api/system/runner/chat/heinzel-actions": () => [chat()],
    "/api/system/runner/chat/confirm": () => {
      status = "done";
      return chat();
    },
  });
  renderPage(<Today />);
  expect(await screen.findByText("Yes, at four.")).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("1");
  await userEvent.click(screen.getByRole("button", { name: "Approve this text for emma@example.com" }));
  expect(await screen.findByText("Approved. It went to emma@example.com.")).toBeInTheDocument();
  expect(screen.queryByText("Yes, at four.")).not.toBeInTheDocument();
  await waitFor(() => expect(document.querySelector("output")).toHaveTextContent("0"));
  expect(screen.getByText("Approved. It went to emma@example.com.")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Waiting for your answer" })).not.toBeInTheDocument();
});

it("goes on showing one of which nobody knows whether it was sent", async () => {
  const letter = { whom: ["emma@example.com"], subject: "Re: Tea", text: "Yes, at four.", leaves: "Now.", more: [] };
  const open = { ...proposal, id: "a1", status: "uncertain", result: "hz can't tell.", letter };
  const left = { ...open, id: "a2", settled: true };
  mockApi({
    "/api/heinzel/sessions": { sessions: [session(pip, "Pip", 1)] },
    "/api/heinzel/jobs": heinzelJobs({}),
    "/api/system/runner/chat/heinzel-actions": [
      {
        id: "0123456789abcdef",
        personal_session_id: pip,
        context: { kind: "heinzel", ref: pip },
        actions: [open, left],
        messages: [],
      },
    ],
  });
  renderPage(<Today />);
  expect(await screen.findAllByRole("region", { name: "Was this sent?" })).toHaveLength(1);
  expect(document.querySelector("output")).toHaveTextContent("1");
});

it("says nothing when nobody waits", async () => {
  mockApi({ "/api/heinzel/sessions": { sessions: [session("hz-quiet", "Mo", 0)] } });
  const { container } = renderPage(<Today />);
  await waitFor(() => expect(container.querySelector("output")).toHaveTextContent("0"));
  expect(screen.queryByRole("heading")).not.toBeInTheDocument();
});

/** Pip has a letter, and Mo a tool if `both`; a press on the letter ends as `status`. Says what was pressed. */
function twoHeinzels({ both, status }: { both: boolean; status: string }) {
  const mo = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
  const text = { whom: ["emma@example.com"], subject: "Re: Tea", text: "Yes, at four.", leaves: "Now.", more: [] };
  const mail = { ...proposal, id: "a1", module: "mail", operation: "post-answer", values: [], letter: text };
  let first: object = mail;
  const chat = (of: string) => ({
    id: of === pip ? "0123456789abcdef" : "fedcba9876543210",
    personal_session_id: of,
    context: { kind: "heinzel", ref: of },
    actions: [
      of === pip
        ? first
        : { ...proposal, module: "mcp:1", operation: "delete_page", does: "use “delete page” of “Wiki”" },
    ],
    messages: [],
  });
  const waits = () => (first === mail || status === "uncertain" ? 1 : 0);
  const { calls } = mockApi({
    "/api/heinzel/sessions": () => ({
      sessions: [session(pip, "Pip", waits()), ...(both ? [session(mo, "Mo", 1)] : [])],
    }),
    "/api/heinzel/jobs": heinzelJobs({}),
    "/api/system/runner/chat/heinzel-actions": ({ url }: Request) => [chat(url.includes(mo) ? mo : pip)],
    "/api/system/runner/chat/confirm": ({ url }: Request) => {
      if (url.includes("fedcba9876543210")) return chat(mo);
      first = { ...mail, status, result: "hz can't tell.", decided: "2026-12-26T08:00:00Z" };
      return chat(pip);
    },
  });
  renderPage(<Today />);
  return () => calls.filter(({ url }) => url.includes("/confirm")).length;
}

it.each([
  { both: true, status: "done", next: "Do it", why: "another Heinzel's card of the same number moves up" },
  { both: false, status: "uncertain", next: "Send again anyway", why: "the card itself asks something else now" },
])("takes no press meant for the card before it: $why", async ({ both, status, next }) => {
  vi.spyOn(performance, "now").mockReturnValue(1000); // no time goes by
  const pressed = twoHeinzels({ both, status });
  fireEvent.click(await screen.findByRole("button", { name: /^Approve/ }), { detail: 1 });
  await waitFor(() => expect(screen.queryByRole("button", { name: /^Approve/ })).not.toBeInTheDocument());
  const button = await screen.findByRole("button", { name: next });
  await waitFor(() => expect(button).toBeEnabled());
  fireEvent.click(button, { detail: 1 });
  await new Promise((done) => setTimeout(done, 50));
  expect(pressed()).toBe(1);
});
