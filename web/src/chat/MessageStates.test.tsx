// A message without an answer has one line (ADR 0157): what happened, "Try again" and "Leave it". The chat goes on
// either way and nothing is sent twice. The server here keeps a small journal, as the real one does, so each test asks
// what was really accepted, begun and set aside, not which button was pressed.

import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { routes } from "@/App";
import { dropSessionToken } from "@/api/token";
import { Providers, queryClient } from "@/app/providers";
import { queueDurableSend, withoutWords, withWords } from "@/chat/durableDraft";
import { base } from "@/test/chat";
import { dataRights } from "@/test/dataRights";
import { ownComputer } from "@/test/ownComputer";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = "2026-11-14T09:00:00Z";

type Status = "pending" | "unresolved" | "abandoned" | "completed";
type Turn = {
  id: string;
  text: string;
  status: Status;
  running?: boolean;
  tools?: number;
  origin?: string;
  at?: string;
  why?: string;
};
type Failure = { status: number; body: object };

/** A journal of turns behind the chat's own calls. `answer` decides each launch: a reply's text, or how it fails. */
function journal(
  turns: Turn[],
  answer: (turn: Turn, launch: number) => string | Failure = (turn) => `Answer to ${turn.text}`,
  extra: Record<string, unknown> = {},
) {
  const launched: string[] = [];
  const left: Array<{ id: string; expected: string }> = [];
  const find = (id: string | null) => turns.find((turn) => turn.id === id);
  const unknown = { status: 400, body: { error: "This message has no authenticated user-chat origin" } };
  const message = (turn: Turn, index: number) => ({
    id: turn.id,
    seq: 2 * index + 1,
    role: "user",
    origin: turn.origin ?? "web-session",
    text: turn.text,
    at: turn.at ?? at,
    status: "pending",
  });
  const { calls } = mockApi({
    ...base,
    "/api/system/runner/chat/heinzel-actions": () => [],
    ...dataRights(helmi),
    "/api/heinzel/sessions": {
      sessions: [
        { session_id: helmi, name: "Helmi", state: "awake", activity: "working", last_seq: 1, updated_at: at },
      ],
    },
    "/api/heinzel/session": (request: Request) => {
      const session = new URL(request.url).searchParams.get("session_id");
      if (session !== helmi) return { session_id: session, heinzel_id: session, name: "Mira", messages: [] };
      const open = turns.findIndex((turn) => turn.status === "pending" || turn.status === "unresolved");
      return {
        session_id: helmi,
        heinzel_id: helmi,
        name: "Helmi",
        messages: turns.flatMap((turn, index) => [
          message(turn, index),
          ...(turn.status === "completed"
            ? [{ id: `reply-${turn.id}`, seq: 2 * index + 2, role: "assistant", text: `Answer to ${turn.text}`, at }]
            : []),
        ]),
        queue_head: open < 0 ? null : message(turns[open] as Turn, open),
        set_aside: turns.filter((turn) => turn.status === "abandoned").map((turn) => turn.id),
      };
    },
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.clone().json();
      if (!find(body.request_id)) turns.push({ id: body.request_id, text: body.message, status: "pending" });
      return { session_id: helmi, request_id: body.request_id, disposition: "accepted", inbox_position: 1 };
    },
    "/api/heinzel/answer-chat": async (request: Request) => {
      const { request_id } = await request.clone().json();
      const turn = find(request_id);
      if (!turn) return unknown;
      if (turn.status !== "completed" && turn.status !== "pending")
        return { status: 400, body: { error: "This turn cannot be retried" } };
      if (turn.status === "pending") {
        launched.push(turn.id);
        // The answer goes past what hz was cut off in before it, as the real one does.
        for (const earlier of turns.slice(0, turns.indexOf(turn)))
          if (earlier.status === "unresolved" && !earlier.running) earlier.status = "abandoned";
        const outcome = answer(turn, launched.length);
        if (typeof outcome !== "string") return outcome;
        turn.status = "completed";
      }
      return {
        session_id: helmi,
        request_id,
        message: { id: `reply-${turn.id}`, seq: 99, role: "assistant", text: `Answer to ${turn.text}` },
      };
    },
    "/api/heinzel/chat-turn-state": (request: Request) => {
      const turn = find(new URL(request.url).searchParams.get("request_id"));
      return turn
        ? {
            session_id: helmi,
            request_id: turn.id,
            status: turn.status,
            running: turn.running ?? false,
            tools: turn.tools ?? 0,
            why: turn.why ?? "",
          }
        : unknown;
    },
    "/api/heinzel/abandon-chat-turn": async (request: Request) => {
      const body = await request.clone().json();
      const turn = find(body.request_id);
      if (!turn) return unknown;
      expect(body.acknowledge_uncertain).toBe(true);
      if (turn.running || turn.status !== body.expected_status)
        return { status: 400, body: { error: "The turn state changed; inspect it and confirm again" } };
      left.push({ id: turn.id, expected: body.expected_status });
      turn.status = "abandoned";
      return { session_id: helmi, request_id: turn.id, status: "abandoned" };
    },
    ...extra,
  });
  return { calls, turns, launched, left };
}

/** As a turn that broke after it had begun: the model was reached, no answer is recorded. */
const breaks = (error: string, code?: string) => (turn: Turn) => {
  turn.status = "unresolved";
  return { status: 400, body: { error, ...(code ? { code } : {}) } };
};
const paths = (calls: Request[], path: string) => calls.filter((request) => new URL(request.url).pathname === path);
const chat = async () => within(await screen.findByRole("complementary", { name: "Chat" }));

async function send(text: string) {
  const user = userEvent.setup();
  const panel = await chat();
  await panel.findByRole("button", { name: /^Helmi.*\. Switch Heinzel$/ });
  await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
  await user.type(panel.getByLabelText("Message Helmi"), text);
  await user.click(panel.getByRole("button", { name: "Send" }));
  return { panel, user };
}
/** What this tab remembers of a message it sent before a reload. */
const remember = (pending: object) =>
  localStorage.setItem(
    `hz.durable.composer.${helmi}`,
    JSON.stringify({ version: 1, session_id: helmi, text: "", pending, agentPending: null, checkInRequest: null }),
  );
const line = (kind: string) => document.querySelector<HTMLElement>(`[data-message-state="${kind}"]`);

beforeEach(ownComputer);
afterEach(() => {
  vi.useRealTimers();
  sessionStorage.clear();
  localStorage.clear();
});

describe("a message without an answer", () => {
  it.each([
    ["Claude’s usage limit is reached.", breaks("redacted status", "subscription_usage_limit")],
    ["The model did not answer in time.", breaks("The model did not answer in time")],
  ])("says in one line that %s", async (reason, answer) => {
    const { launched } = journal([], answer);
    const { container } = renderAt("/doctor");
    const { panel } = await send("Check my notes");
    const failure = await panel.findByRole("alert");
    expect(failure).toHaveTextContent(`Not answered: ${reason}`);
    await waitFor(() => expect(within(failure).getByRole("button", { name: "Try again" })).toBeEnabled());
    expect(within(failure).getAllByRole("button")).toHaveLength(2);
    expect(panel.getAllByText("Check my notes")).toHaveLength(1);
    expect(launched).toHaveLength(1);
    // Nobody works on it, whatever the list of Heinzels still says.
    expect(panel.getByRole("button", { name: "Helmi, Waits for your word. Switch Heinzel" })).toBeInTheDocument();
    await expectAccessible(container);
  });

  it("tries a turn that had begun again as a new message, and shows the words once", async () => {
    let first = true;
    const { launched, left, turns } = journal([], (turn) => {
      if (!first) return "Done";
      first = false;
      return breaks("The model did not answer in time")(turn);
    });
    renderAt("/doctor");
    const { panel, user } = await send("Check my notes");
    const again = await panel.findByRole("button", { name: "Try again" });
    await waitFor(() => expect(again).toBeEnabled());
    await user.dblClick(again);
    expect(await panel.findByText("Answer to Check my notes")).toBeInTheDocument();
    // The old turn was set aside before the new one began, and each began once.
    expect(turns.map((turn) => turn.status)).toEqual(["abandoned", "completed"]);
    expect(left).toEqual([{ id: turns[0]?.id, expected: "unresolved" }]);
    expect(launched).toEqual(turns.map((turn) => turn.id));
    expect(panel.getAllByText("Check my notes")).toHaveLength(1);
    expect(panel.queryByRole("alert")).not.toBeInTheDocument();
    expect(line("queued")).toBeNull();
    await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
  });

  it.each([
    ["this tab sent", true],
    ["another window sent", false],
  ])("keeps a link's words that %s somebody else's when they go out again", async (_who, own) => {
    const words = "Change your job";
    const { turns } = journal([{ id: "link-1", text: words, status: "unresolved" }], () => "Done");
    if (own) remember({ request_id: "link-1", message: words, accepted: true });
    renderAt("/doctor");
    const panel = await chat();
    const again = await panel.findByRole("button", { name: "Try again" });
    await waitFor(() => expect(again).toBeEnabled());
    await userEvent.click(again);
    expect(await panel.findByText(`Answer to ${words}`)).toBeInTheDocument();
    expect(turns.map((turn) => turn.status)).toEqual(["abandoned", "completed"]);
    expect(turns[1]?.id).toMatch(/^link-/);
  });

  it.each([
    ["another device sent", false],
    ["this tab sent without hearing why", true],
  ])("says why of a message that %s", async (_who, own) => {
    const why = "Claude Code is not signed in. Run `claude auth login`.";
    journal([{ id: "typed-1", text: "Check my notes", status: "pending", why }]);
    if (own) remember({ request_id: "typed-1", message: "Check my notes", accepted: true });
    renderAt("/doctor");
    await waitFor(() => expect(line("not-answered")).toHaveTextContent(`Not answered: ${why}`), { timeout: 15_000 });
    expect(within(line("not-answered") as HTMLElement).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("can be left while its AI is signed out, which leaving needs nothing of", async () => {
    const why = "Claude Code is not signed in.";
    const { left } = journal([{ id: "typed-1", text: "Check my notes", status: "pending", why }], undefined, {
      "/api/heinzel/level": {
        ...{ session_id: helmi, level: "auto", provider: null, model: null, profile_revision: 1 },
        ...{ runs_as: null, problem: why, limit: null },
      },
      "/api/ai/access/list": {
        selected: "claude-code",
        options: [
          { name: "claude-code", title: "Claude Code", heinzels: true, status: "not signed in", fix: "", models: [] },
        ],
        uses: [],
      },
    });
    remember({ request_id: "typed-1", message: "Check my notes", accepted: true });
    renderAt("/doctor");
    const panel = await chat();
    await panel.findByText(/needs you to sign in/);
    const leave = await panel.findByRole("button", { name: "Leave it" });
    await waitFor(() => expect(leave).toBeEnabled());
    await userEvent.click(leave);
    await waitFor(() => expect(left).toHaveLength(1));
  });

  it("leaves it, and the chat goes on with the next message", async () => {
    const { launched, left, turns } = journal([], (turn, launch) =>
      launch === 1 ? breaks("The model did not answer in time")(turn) : "Done",
    );
    renderAt("/doctor");
    const { panel, user } = await send("Check my notes");
    const leave = await panel.findByRole("button", { name: "Leave it" });
    await waitFor(() => expect(leave).toBeEnabled());
    await user.dblClick(leave);
    await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
    expect(left).toHaveLength(1);
    expect(launched).toHaveLength(1);
    // It stays in the conversation, quietly marked, with nothing left to decide.
    expect(panel.getByText("Check my notes")).toBeInTheDocument();
    expect(line("left")).toHaveTextContent("Not answered");
    expect(panel.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    expect(panel.getByLabelText("Message Helmi")).toHaveValue("");
    await user.type(panel.getByLabelText("Message Helmi"), "Something else");
    await user.click(panel.getByRole("button", { name: "Send" }));
    expect(await panel.findByText("Answer to Something else")).toBeInTheDocument();
    expect(turns.map((turn) => turn.status)).toEqual(["abandoned", "completed"]);
  });

  it("asks once more with the very same request when the turn never began", async () => {
    const { calls, left, launched, turns } = journal([], (_turn, launch) =>
      launch === 1 ? { status: 503, body: { error: "busy" } } : "Done",
    );
    renderAt("/doctor");
    const { panel, user } = await send("Are you there?");
    const again = await panel.findByRole("button", { name: "Try again" });
    await waitFor(() => expect(again).toBeEnabled());
    await user.click(again);
    expect(await panel.findByText("Answer to Are you there?")).toBeInTheDocument();
    expect(turns).toHaveLength(1);
    expect(launched).toEqual([turns[0]?.id, turns[0]?.id]);
    expect(left).toHaveLength(0);
    expect(paths(calls, "/api/heinzel/chat")).toHaveLength(1);
  });

  it("can be left when the turn never began: the server is told which state was seen", async () => {
    const { left, turns } = journal([], () => ({
      status: 400,
      body: { error: "Sign in to Claude first: login needed" },
    }));
    renderAt("/doctor");
    const { panel, user } = await send("Are you there?");
    // The cause is the sign-in, so the way to mend it stands beside it.
    expect(await panel.findByRole("link", { name: "Check AI access in Settings" })).toHaveAttribute(
      "href",
      expect.stringContaining("settings=ai"),
    );
    const leave = panel.getByRole("button", { name: "Leave it" });
    await waitFor(() => expect(leave).toBeEnabled());
    await user.click(leave);
    await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
    expect(left).toEqual([{ id: turns[0]?.id, expected: "pending" }]);
  });

  it("warns that another try may do something twice once tools were asked for", async () => {
    journal([{ id: "req-1", text: "Mail Mira", status: "unresolved", tools: 2 }]);
    renderAt("/doctor");
    const panel = await chat();
    expect(await panel.findByText(/It had already begun to act/)).toBeInTheDocument();
  });
});

describe("a message that hz was cut off in", () => {
  const first = "Send the invoice";
  const brokeOnce = () =>
    journal([], (turn, launch) => (launch === 1 ? breaks("hz was ended")(turn) : `Answer to ${turn.text}`));

  it("holds nothing up: the next message is answered, and the old one keeps its line and Try again", async () => {
    const { launched, left, turns } = brokeOnce();
    renderAt("/doctor");
    const { panel, user } = await send(first);
    await panel.findByRole("alert");
    const box = composer(panel);
    await waitFor(() => expect(box).toBeEnabled());
    expect(box).toHaveValue("");
    await user.type(box, "Will it rain?{Enter}");
    expect(await panel.findByText("Answer to Will it rain?")).toBeInTheDocument();
    // Nobody pressed anything, and nothing of the old one was begun again.
    expect(turns.map((turn) => [turn.text, turn.status])).toEqual([
      [first, "abandoned"],
      ["Will it rain?", "completed"],
    ]);
    expect(launched).toEqual(turns.map((turn) => turn.id));
    expect(left).toEqual([]);
    expect(panel.queryByRole("alert")).not.toBeInTheDocument();
    expect(panel.getAllByText(first)).toHaveLength(1);
    await user.click(within(line("left") as HTMLElement).getByText("Not answered"));
    expect(line("left")).toHaveTextContent("hz was ended.");
    await waitFor(() => expect(panel.getByRole("button", { name: "Try again" })).toBeEnabled());
    expect(box).toHaveValue("");
  });

  it("keeps its line while the next message is being answered", async () => {
    let finish: (answer: string) => void = () => {};
    const { turns } = journal([{ id: "old", text: first, status: "unresolved" }], undefined, {
      "/api/heinzel/answer-chat": async (request: Request) => {
        const { request_id } = await request.clone().json();
        const text = await new Promise<string>((resolve) => {
          finish = resolve;
        });
        for (const turn of turns) turn.status = turn.id === request_id ? "completed" : "abandoned";
        return {
          session_id: helmi,
          request_id,
          message: { id: `reply-${request_id}`, seq: 99, role: "assistant", text },
        };
      },
    });
    renderAt("/doctor");
    const { panel } = await send("Will it rain?");
    await waitFor(() => expect(turns).toHaveLength(2));
    await waitFor(() => expect(line("left")).toHaveTextContent("Not answered"));
    expect(panel.queryByRole("button", { name: "Leave it" })).not.toBeInTheDocument();
    act(() => finish("Answer to Will it rain?"));
    expect(await panel.findByText("Answer to Will it rain?")).toBeInTheDocument();
    expect(line("left")).toHaveTextContent("Not answered");
  });

  it("does not take the same words for its own while they are typed once more", async () => {
    brokeOnce();
    renderAt("/doctor");
    const { panel, user } = await send(first);
    await waitFor(() => expect(composer(panel)).toBeEnabled());
    await user.type(composer(panel), first);
    expect(composer(panel)).toHaveValue(first);
    await user.click(panel.getByRole("button", { name: "Send" }));
    expect(await panel.findByText(`Answer to ${first}`)).toBeInTheDocument();
    expect(composer(panel)).toHaveValue("");
    expect(panel.getAllByText(first)).toHaveLength(1);
  });

  it("can still be tried again, and what was typed meanwhile stays", async () => {
    brokeOnce();
    renderAt("/doctor");
    const { panel, user } = await send(first);
    await waitFor(() => expect(composer(panel)).toBeEnabled());
    await user.type(composer(panel), "And then the letter");
    await user.click(panel.getByRole("button", { name: "Try again" }));
    expect(await panel.findByText(`Answer to ${first}`)).toBeInTheDocument();
    await waitFor(() => expect(composer(panel)).toHaveValue("And then the letter"));
  });

  it("shows only the new words of the page's box beside it, and sends them past it", async () => {
    remember({ request_id: "old", message: first, accepted: true });
    const { turns } = journal([{ id: "old", text: first, status: "unresolved" }]);
    renderAt("/doctor");
    const panel = await chat();
    await waitFor(() => expect(composer(panel)).toBeEnabled());
    act(() => void queueDurableSend(helmi, "Will it rain?", "typed"));
    await waitFor(() => expect(composer(panel)).toHaveValue("Will it rain?"));
    await userEvent.setup().click(panel.getByRole("button", { name: "Send" }));
    expect(await panel.findByText("Answer to Will it rain?")).toBeInTheDocument();
    expect(turns.map((turn) => turn.status)).toEqual(["abandoned", "completed"]);
    expect(composer(panel)).toHaveValue("");
  });

  it("is not one that still runs: words written now go to that answer, and nothing is left", async () => {
    const { launched, left } = journal([{ id: "old", text: first, status: "unresolved", running: true }]);
    renderAt("/doctor");
    const panel = await chat();
    expect(await panel.findByText("thinks …")).toBeInTheDocument();
    await waitFor(() => expect(composer(panel)).toBeEnabled());
    await userEvent.setup().type(composer(panel), "And then the letter{Enter}");
    expect(await panel.findByText("Will be read at the next step")).toBeInTheDocument();
    expect([...launched, ...left]).toHaveLength(0);
  });

  it("is not one that was never begun: the next message waits for that", async () => {
    journal([{ id: "old", text: first, status: "pending" }]);
    renderAt("/doctor");
    const panel = await chat();
    expect(await panel.findByText(/^Not answered/)).toBeInTheDocument();
    expect(composer(panel)).toBeDisabled();
  });
});

describe("a chat while hz is slow", () => {
  /** From `stop.reads` on no read is answered any more; what is sent still is, unless `stop.all`. */
  function slow() {
    const stop = { reads: false, all: false };
    const real = fetch;
    vi.stubGlobal("fetch", (request: Request) =>
      stop.all || (stop.reads && request.method === "GET") ? new Promise(() => {}) : real(request),
    );
    return stop;
  }

  it("shows the words, and that it is at it, with the press, and takes the next ones", async () => {
    journal([]);
    const stop = slow();
    renderAt("/doctor");
    const panel = await chat();
    await waitFor(() => expect(composer(panel)).toBeEnabled());
    const user = userEvent.setup();
    await user.type(composer(panel), "Are you there?");
    stop.all = true;
    act(() => panel.getByRole("button", { name: "Send" }).click());
    // Nothing is waited for here: hz has not even heard of it.
    expect(panel.getByText("Are you there?")).toBeInTheDocument();
    expect(document.querySelector("[data-working-line]")).toHaveTextContent("Sending…");
    expect(composer(panel)).toHaveValue("");
    await user.type(composer(panel), "One more thing");
    expect(composer(panel)).toHaveValue("One more thing");
  });

  it("is ready with the answer, though the list is never read again", async () => {
    let stop = { reads: false, all: false };
    journal([], (turn) => {
      stop.reads = true;
      return `Answer to ${turn.text}`;
    });
    stop = slow();
    renderAt("/doctor");
    const { panel } = await send("Are you there?");
    expect(await panel.findByText("Answer to Are you there?")).toBeInTheDocument();
    expect(stop.reads).toBe(true);
    // In the very state that shows the answer.
    expect(panel.getByText("Are you there?")).toBeInTheDocument();
    expect(document.querySelector("[data-working-line]")).toBeNull();
    expect(composer(panel)).toBeEnabled();
    expect(panel.getByRole("button", { name: "Send" })).toBeInTheDocument();
    expect(panel.getByRole("button", { name: /^Helmi.*\. Switch Heinzel$/ })).not.toHaveAccessibleName(/Working/);
  });
});

describe("a message that never reached hz", () => {
  it("says Not sent and tries the same request again", async () => {
    let tries = 0;
    const { calls } = journal([], undefined, {
      "/api/heinzel/chat": async (request: Request) => {
        tries += 1;
        if (tries === 1) return { status: 503, body: { detail: "acknowledgement lost" } };
        const body = await request.clone().json();
        return { session_id: helmi, request_id: body.request_id, disposition: "accepted", inbox_position: 1 };
      },
    });
    renderAt("/doctor");
    const { panel, user } = await send("Good morning");
    const failure = await panel.findByRole("alert");
    expect(failure).toHaveTextContent("Not sent: hz could not be reached.");
    expect(panel.getByRole("button", { name: "Send" })).toBeDisabled();
    await user.click(within(failure).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(paths(calls, "/api/heinzel/answer-chat")).toHaveLength(1));
    const sent = await Promise.all(paths(calls, "/api/heinzel/chat").map((request) => request.clone().json()));
    expect(sent).toHaveLength(2);
    expect(sent[1].request_id).toBe(sent[0].request_id);
  });

  it("gives the words back to the composer when it is left", async () => {
    journal([], undefined, { "/api/heinzel/chat": { status: 400, body: { error: "Too much at once" } } });
    renderAt("/doctor");
    const { panel, user } = await send("Good morning");
    await user.click(await panel.findByRole("button", { name: "Leave it" }));
    await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toHaveValue("Good morning"));
    expect(panel.getByLabelText("Message Helmi")).toBeEnabled();
    expect(panel.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("is not handed back when hz had it after all: only the acknowledgement was lost", async () => {
    const { turns, left } = journal([], undefined, {
      "/api/heinzel/chat": async (request: Request) => {
        const body = await request.clone().json();
        turns.push({ id: body.request_id, text: body.message, status: "pending" });
        return { status: 503, body: { detail: "acknowledgement lost" } };
      },
    });
    renderAt("/doctor");
    const { panel, user } = await send("Good morning");
    await user.click(await panel.findByRole("button", { name: "Leave it" }));
    await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
    expect(panel.getByLabelText("Message Helmi")).toHaveValue("");
    expect(left).toHaveLength(1);
    expect(panel.getAllByText("Good morning")).toHaveLength(1);
  });
});

describe("after a reload", () => {
  const sent = { request_id: "req-1", message: "Check my notes", accepted: true };

  it("shows the failure and its cause without announcing it", async () => {
    remember({ ...sent, reason: "The model did not answer in time." });
    journal([{ id: "req-1", text: "Check my notes", status: "unresolved" }]);
    renderAt("/doctor");
    const panel = await chat();
    const text = await panel.findByText(/The model did not answer in time\./);
    expect(text.closest("[data-message-state]")).not.toHaveAttribute("role");
    expect(panel.getByRole("button", { name: "Try again" })).toBeEnabled();
    expect(panel.getByRole("button", { name: "Leave it" })).toBeEnabled();
  });

  it("waits for a turn that still runs, then shows its answer: nothing is called failed too early", async () => {
    remember(sent);
    const { turns, launched, left } = journal([
      { id: "req-1", text: "Check my notes", status: "unresolved", running: true },
    ]);
    renderAt("/doctor");
    const panel = await chat();
    expect(await panel.findByText("thinks …")).toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    Object.assign(turns[0] as Turn, { status: "completed", running: false });
    expect(await panel.findByText("Answer to Check my notes", {}, { timeout: 5000 })).toBeInTheDocument();
    await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
    expect(localStorage.getItem(`hz.durable.composer.${helmi}`)).toBeNull();
    expect([...launched, ...left]).toHaveLength(0);
  });

  it("waits a moment for a turn hz is about to begin, then shows its answer without a tap", async () => {
    remember(sent);
    const { turns } = journal([
      { id: "req-1", text: "Check my notes", status: "pending", at: new Date().toISOString() },
    ]);
    renderAt("/doctor");
    const panel = await chat();
    expect(await panel.findByText("thinks …")).toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    Object.assign(turns[0] as Turn, { status: "completed" });
    expect(await panel.findByText("Answer to Check my notes", {}, { timeout: 5000 })).toBeInTheDocument();
  });

  it("calls it unanswered once the moment is over, and sees an answer that comes even later", async () => {
    remember(sent);
    const { turns } = journal([
      { id: "req-1", text: "Check my notes", status: "pending", at: new Date(Date.now() - 18_500).toISOString() },
    ]);
    renderAt("/doctor");
    const panel = await chat();
    expect(await panel.findByText("thinks …")).toBeInTheDocument();
    expect(await panel.findByRole("button", { name: "Try again" }, { timeout: 8000 })).toBeInTheDocument();
    Object.assign(turns[0] as Turn, { status: "completed" });
    expect(await panel.findByText("Answer to Check my notes", {}, { timeout: 5000 })).toBeInTheDocument();
  }, 20_000);

  it("does not wait for one that is known to have failed", async () => {
    remember({ ...sent, reason: "Sign in to Claude first." });
    journal([{ id: "req-1", text: "Check my notes", status: "pending", at: new Date().toISOString() }]);
    renderAt("/doctor");
    expect(await (await chat()).findByText(/Sign in to Claude first\./)).toBeInTheDocument();
  });

  it("sends a turn that was set aside elsewhere as a new message", async () => {
    remember(sent);
    const { turns, launched } = journal([{ id: "req-1", text: "Check my notes", status: "abandoned" }]);
    renderAt("/doctor");
    const panel = await chat();
    await userEvent.click(await panel.findByRole("button", { name: "Try again" }));
    expect(await panel.findByText("Answer to Check my notes")).toBeInTheDocument();
    expect(launched).toEqual([turns[1]?.id]);
  });
});

describe("the one server decides", () => {
  it("does nothing while the turn still runs, and says so", async () => {
    const { turns, launched, left } = journal([{ id: "req-1", text: "Check my notes", status: "unresolved" }]);
    renderAt("/doctor");
    const panel = await chat();
    const again = await panel.findByRole("button", { name: "Try again" });
    Object.assign(turns[0] as Turn, { running: true });
    await userEvent.click(again);
    await waitFor(() => expect(panel.getByText(/thinks …|still being answered/)).toBeInTheDocument());
    expect([...launched, ...left]).toHaveLength(0);
    expect(turns).toHaveLength(1);
  });

  it.each(["Try again", "Leave it"])(
    "sends nothing when the server cannot tell how the turn stands (%s)",
    async (press) => {
      remember({ request_id: "req-1", message: "Check my notes", accepted: true });
      const { calls, turns } = journal([{ id: "req-1", text: "Check my notes", status: "unresolved" }], undefined, {
        "/api/heinzel/chat-turn-state": { status: 400, body: { error: "This turn has inconsistent recorded state" } },
      });
      renderAt("/doctor");
      const panel = await chat();
      const button = await panel.findByRole("button", { name: press });
      await waitFor(() => expect(button).toBeEnabled());
      await userEvent.click(button);
      expect(await panel.findByRole("alert")).toHaveTextContent("This turn has inconsistent recorded state.");
      expect(turns).toHaveLength(1);
      for (const path of ["chat", "answer-chat", "abandon-chat-turn"])
        expect(paths(calls, `/api/heinzel/${path}`)).toHaveLength(0);
      // The words are not handed back either: hz has them.
      expect(panel.getByLabelText("Message Helmi")).toHaveValue("");
    },
  );

  it("believes the record when the acknowledgement of leaving it gets lost", async () => {
    const { turns, launched } = journal([{ id: "req-1", text: "Check my notes", status: "unresolved" }], undefined, {
      "/api/heinzel/abandon-chat-turn": () => {
        Object.assign(turns[0] as Turn, { status: "abandoned" });
        return { status: 503, body: { error: "lost" } };
      },
    });
    renderAt("/doctor");
    const panel = await chat();
    await userEvent.click(await panel.findByRole("button", { name: "Leave it" }));
    await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
    expect(launched).toHaveLength(0);
  });

  it("keeps the line and sends nothing when it could not be left", async () => {
    const { turns, launched } = journal([{ id: "req-1", text: "Check my notes", status: "unresolved" }], undefined, {
      "/api/heinzel/abandon-chat-turn": { status: 400, body: { error: "The journal is damaged" } },
    });
    renderAt("/doctor");
    const panel = await chat();
    await userEvent.click(await panel.findByRole("button", { name: "Try again" }));
    expect(await panel.findByRole("alert")).toHaveTextContent("Not answered: The journal is damaged.");
    expect(turns).toHaveLength(1);
    expect(launched).toHaveLength(0);
    expect(panel.getByRole("button", { name: "Leave it" })).toBeEnabled();
  });

  it.each(["authority", "session", "unmount"])("sends nothing once the %s changed meanwhile", async (change) => {
    let release: ((value: unknown) => void) | undefined;
    let held: Request | undefined;
    let hold = false;
    const { calls } = journal([{ id: "earlier", text: "Earlier", status: "unresolved" }], undefined, {
      "/api/heinzel/chat-turn-state": (request: Request) => {
        const state = { session_id: helmi, request_id: "earlier", status: "unresolved", running: false, tools: 0 };
        if (!hold) return state;
        held = request;
        hold = false;
        return new Promise((resolve) => {
          release = resolve;
        });
      },
    });
    sessionStorage.setItem("hz.token", "test-token");
    const router = createMemoryRouter(routes, { initialEntries: ["/doctor"] });
    const view = render(
      <Providers client={queryClient()}>
        <RouterProvider router={router} />
      </Providers>,
    );
    const again = await (await chat()).findByRole("button", { name: "Try again" });
    hold = true;
    await userEvent.click(again);
    await waitFor(() => expect(release).toBeDefined());
    if (change === "authority")
      act(() => {
        sessionStorage.setItem("hz.token", "replacement-token");
        window.dispatchEvent(new Event("storage"));
      });
    else if (change === "session")
      await act(async () => router.navigate("/heinzel?chat=hz-01ARZ3NDEKTSV4RRFFQ69G5FAW"));
    else view.unmount();
    await act(async () =>
      release?.({ session_id: helmi, request_id: "earlier", status: "unresolved", running: false, tools: 0 }),
    );
    expect(held?.signal.aborted).toBe(true);
    for (const path of ["chat", "answer-chat", "abandon-chat-turn"])
      expect(paths(calls, `/api/heinzel/${path}`)).toHaveLength(0);
  });
});

describe("a message another window sent", () => {
  it("is answered from here in its turn, then the next one", async () => {
    const { launched } = journal([
      { id: "first", text: "First", status: "pending" },
      { id: "second", text: "Second", status: "pending" },
    ]);
    renderAt("/doctor");
    const panel = await chat();
    const again = await panel.findByRole("button", { name: "Try again" });
    // Only the first can be answered now; the other waits behind it and says so.
    expect(line("queued")).toHaveTextContent("Queued · after the one above");
    expect(line("not-answered")?.closest("[data-message-speaker]")).toHaveTextContent("First");
    await userEvent.click(again);
    expect(await panel.findByText("Answer to First")).toBeInTheDocument();
    await waitFor(() => expect(line("not-answered")?.closest("[data-message-speaker]")).toHaveTextContent("Second"));
    expect(launched).toEqual(["first"]);
  });

  it("is given a moment before it counts as not answered", async () => {
    journal([{ id: "menubar", text: "Summarise today", status: "pending", at: new Date().toISOString() }]);
    renderAt("/doctor");
    const panel = await chat();
    expect(await panel.findByText("thinks …")).toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Leave it" })).not.toBeInTheDocument();
  });

  it("can only be left when it came from the background service or its words are gone", async () => {
    const { left } = journal([{ id: "wake", text: "Wake", status: "unresolved", origin: "daemon" }]);
    renderAt("/doctor");
    const panel = await chat();
    const failure = (await panel.findByText(/The background service did not finish it\./)).closest(
      "[data-message-state]",
    ) as HTMLElement;
    expect(within(failure).queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    await userEvent.click(within(failure).getByRole("button", { name: "Leave it" }));
    await waitFor(() => expect(left).toEqual([{ id: "wake", expected: "unresolved" }]));
    await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
  });

  it("stands beside the composer when its bubble is on another page", async () => {
    const old = { id: "old", seq: 1, role: "user", origin: "web-session", text: "No longer retained", at };
    const { left } = journal([{ id: "old", text: "No longer retained", status: "pending" }], undefined, {
      "/api/heinzel/session": () => ({
        session_id: helmi,
        heinzel_id: helmi,
        name: "Helmi",
        messages: [{ id: "r", seq: 9, role: "assistant", text: "Reply 49", at }],
        queue_head: left.length ? null : { ...old, status: "expired" },
        set_aside: [],
      }),
    });
    renderAt("/doctor");
    const panel = await chat();
    const place = await panel.findByRole("region", { name: "An earlier message without an answer" });
    expect(place).toHaveTextContent("Its words are no longer kept.");
    expect(place.parentElement).toContainElement(panel.getByLabelText("Message Helmi"));
    expect(within(place).queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    await userEvent.click(within(place).getByRole("button", { name: "Leave it" }));
    await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
    expect(left).toEqual([{ id: "old", expected: "pending" }]);
  });
});

const composer = (panel: Awaited<ReturnType<typeof chat>>) =>
  panel.getByLabelText("Message Helmi") as HTMLTextAreaElement;
const refuses = { "/api/heinzel/chat": { status: 400, body: { error: "Too much at once" } } };

/** A message of another window that broke, tried again here while hz refuses it, then left. */
async function retriedHereAndLeft(message: string, draft: string) {
  const { turns } = journal([{ id: "done", text: "Hi", status: "completed" }], undefined, refuses);
  const view = renderAt("/doctor");
  const panel = await chat();
  const user = userEvent.setup();
  await waitFor(() => expect(composer(panel)).toBeEnabled());
  if (draft) await user.type(composer(panel), draft);
  turns.push({ id: "elsewhere", text: message, status: "unresolved" });
  await act(async () => view.client.invalidateQueries({ queryKey: ["heinzel", "session", helmi] }));
  await user.click(await panel.findByRole("button", { name: "Try again" }));
  await panel.findByText(/Not sent/);
  await user.click(await panel.findByRole("button", { name: "Leave it" }));
  await waitFor(() => expect(composer(panel)).toBeEnabled());
  return panel;
}

describe("Leave it on a message hz never got keeps every other word", () => {
  it("keeps what a Shortcut or Ask Helmi added to the draft meanwhile", async () => {
    journal([], undefined, refuses);
    renderAt("/doctor");
    const { panel, user } = await send("Good morning");
    const leave = await panel.findByRole("button", { name: "Leave it" });
    act(() => {
      expect(queueDurableSend(helmi, "Remind me of the tax papers", "link")).toBe("busy");
    });
    await user.click(leave);
    await waitFor(() => expect(composer(panel)).toBeEnabled());
    expect(composer(panel).value).toContain("Good morning");
    expect(composer(panel).value).toContain("Remind me of the tax papers");
  });
  it("keeps a draft typed here before another window's message was tried again", async () => {
    const panel = await retriedHereAndLeft("From my phone", "My long draft");
    expect(composer(panel).value).toContain("My long draft");
  });
  it("can still read the draft after a reload when the message was longer than the composer takes", async () => {
    await retriedHereAndLeft("x".repeat(4500), "");
    cleanup(); // the same tab, opened again
    renderAt("/doctor");
    const again = await chat();
    await waitFor(() => expect(composer(again)).toBeEnabled());
    expect(composer(again).value).toHaveLength(4500);
  });

  it("takes only the sent words out once they are answered: what was added meanwhile stays", async () => {
    let release: (() => void) | undefined;
    const { turns } = journal([], undefined, {
      "/api/heinzel/answer-chat": async (request: Request) => {
        const { request_id } = await request.clone().json();
        await new Promise<void>((resolve) => {
          release = resolve;
        });
        Object.assign(turns[0] as Turn, { status: "completed" });
        return { session_id: helmi, request_id, message: { id: "r", seq: 9, role: "assistant", text: "Done" } };
      },
    });
    renderAt("/doctor");
    const { panel } = await send("Good morning");
    await waitFor(() => expect(release).toBeDefined());
    act(() => void queueDurableSend(helmi, "Remind me of the tax papers", "link"));
    act(() => release?.());
    expect(await panel.findByText("Answer to Good morning")).toBeInTheDocument();
    await waitFor(() => expect(composer(panel)).toBeEnabled());
    expect(composer(panel).value).toBe("Remind me of the tax papers");
  });

  it("never loses or doubles a word, whichever way the texts meet", () => {
    expect(withWords("", "A")).toBe("A");
    expect(withWords("A", "A")).toBe("A");
    expect(withWords("A\n\nB", "A")).toBe("A\n\nB");
    expect(withWords("B", "A")).toBe("A\n\nB");
    expect(withWords("Abc", "A")).toBe("A\n\nAbc");
    expect(withoutWords("A", "A")).toBe("");
    expect(withoutWords("A\n\nB", "A")).toBe("B");
    // A draft of its own stays, also one that only begins like the message.
    expect(withoutWords("B", "A")).toBe("B");
    expect(withoutWords("Abc", "A")).toBe("Abc");
  });
});

describe("an unsent message kept on this computer", () => {
  const KEY = `hz.durable.composer.${helmi}`;
  const kept = (text: string, more: object = {}) =>
    JSON.stringify({
      version: 1,
      session_id: helmi,
      saved_at: Date.now(),
      text,
      pending: null,
      agentPending: null,
      checkInRequest: null,
      ...more,
    });
  const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));

  it("is not written again after signing out, when a message was on its way", async () => {
    sessionStorage.setItem("hz.token", "session");
    let answer: ((response: object) => void) | undefined;
    journal([], undefined, {
      "/api/heinzel/chat": () =>
        new Promise((done) => {
          answer = done as (response: object) => void;
        }),
    });
    renderAt("/doctor");
    await send("My private words");
    await waitFor(() => expect(answer).toBeDefined());
    act(() => dropSessionToken());
    expect(localStorage.getItem(KEY)).toBeNull();
    await act(async () => {
      answer?.({ status: 401, body: { error: "Sign in" } });
      await pause(300);
    });
    expect(localStorage.getItem(KEY)).toBeNull();
  });

  it("is not called failed in a second window while the first one waits for the answer", async () => {
    const { turns } = journal([{ id: "done", text: "Hi", status: "completed" }]);
    renderAt("/doctor");
    const panel = await chat();
    await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
    const firstWindow = async (pending: object) => {
      const value = kept("Good morning", { pending });
      localStorage.setItem(KEY, value);
      await act(async () => {
        window.dispatchEvent(new StorageEvent("storage", { key: KEY, newValue: value, storageArea: localStorage }));
        await pause(200);
      });
    };
    await firstWindow({ request_id: "r-9", message: "Good morning" });
    const early = panel.queryByText(/Not sent/);
    turns.push({ id: "r-9", text: "Good morning", status: "pending", at: new Date().toISOString() });
    await firstWindow({ request_id: "r-9", message: "Good morning", accepted: true });
    Object.assign(turns[1] as Turn, { status: "unresolved", running: true });
    await act(() => pause(4500));
    expect([early, panel.queryByText(/Not answered/)]).toEqual([null, null]);
  }, 20_000);
});
