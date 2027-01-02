import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { routes } from "@/App";
import { daemonStatusKey } from "@/api/daemon";
import { Providers, queryClient } from "@/app/providers";
import { DurableSession, grownReply } from "@/chat/DurableSession";
import { queueDurableSend } from "@/chat/durableDraft";
import { preserveUpdateWork } from "@/features/runtime/updates/work";
import { HeinzelPage } from "@/heinzel/HeinzelPage";
import { dayHeading, timeOfDay } from "@/lib/dayTime";
import { ownZone } from "@/lib/ownZone";
import { frame } from "@/test/chat";
import { dataRights } from "@/test/dataRights";
import { config, shell } from "@/test/fixtures";
import { openRecords } from "@/test/heinzelPage";
import { InsideAround } from "@/test/insideAround";
import { keptMessages } from "@/test/keptMessage";
import { lookInside, openInside, searchThisChat } from "@/test/lookInside";
import { ownComputer } from "@/test/ownComputer";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const sessionId = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";

const snapshot = {
  session_id: sessionId,
  name: "Personal helper",
  messages: [{ id: "m1", seq: 1, role: "user", text: "Hello", status: "pending" }],
};
function historySearchConfig(...otherFeatures: string[]) {
  return {
    ...config,
    settings: [
      ...config.settings,
      {
        section: "hz",
        key: "features",
        value: [...otherFeatures],
        description: "Preview features",
        env: "HZ_FEATURES",
      },
    ],
  };
}

const proposedSchedule = {
  summary: "Five-minute check-in",
  cron: "*/5 * * * *",
  timezone: "Europe/Berlin",
  status: "proposed",
  contract_version: 1,
  revision: 1,
  preview_hash: "a".repeat(64),
};

const reviewChat = {
  id: "0123456789abcdef",
  personal_session_id: sessionId,
  title: "Check-in approval",
  messages: [],
  actions: [
    {
      id: "a1",
      tool: "heinzel_schedule_control",
      module: "heinzel",
      operation: "schedule-control",
      command: "hz heinzel schedule-control",
      arguments: {
        session_id: sessionId,
        request_id: "approval-request",
        expected_revision: 1,
        action: "activate",
        expected_contract_version: 1,
        expected_preview_hash: "a".repeat(64),
      },
      status: "pending",
      mcp_authorized: false,
    },
  ],
  costs: { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2 },
};
const approvedChat = {
  ...reviewChat,
  actions: [{ ...reviewChat.actions[0], status: "done", result: "schedule active" }],
  messages: [{ role: "action", text: "Ran `hz heinzel schedule-control`: schedule active" }],
};

beforeEach(ownComputer);
afterEach(() => sessionStorage.clear());

describe("personal conversation links", () => {
  it("shows an unsupported owner-bound model policy without permitting approval", async () => {
    const review = {
      request_id: "policy-one",
      revision: 1,
      access: "pydantic-ai",
      model: "openai:example",
      requests: 1,
      total_tokens: 100,
      output_tokens: 10,
      timeout_seconds: 10,
      message_cap_usd: "1",
      session_cap_usd: "2",
      owner_cap_usd: "3",
      allowed_tools: {},
      allowed_skill_tools: [],
    };
    const chat = {
      ...reviewChat,
      actions: [
        {
          ...reviewChat.actions[0],
          operation: "approve-model-grant",
          status: "pending",
          arguments: { session_id: sessionId, request_id: "policy-one", review },
        },
      ],
    };
    const { calls } = mockApi({ ...shell, "/api/heinzel/session": snapshot, "/api/system/runner/chat/show": chat });
    renderAt(`/heinzel?chat=${sessionId}&agent-chat=${chat.id}&approval-chat=${chat.id}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    const card = within(await panel.findByRole("region", { name: "Model policy review" }));
    expect(panel.getAllByRole("region", { name: "Model policy review" })).toHaveLength(1);
    expect(card.getByText(/Confirmation is unavailable for this model policy/)).toBeInTheDocument();
    expect(card.getByText(/openai:example/)).toHaveTextContent('"request_id": "policy-one"');
    expect(card.queryByRole("button")).not.toBeInTheDocument();
    expect(calls.filter((request) => request.method === "POST")).toHaveLength(0);
  });

  it("confirms only the exact current bound policy after explicit review", async () => {
    const review = {
      request_id: "policy-one",
      revision: 1,
      access: "pydantic-ai",
      model: "openai:gpt-4.1-mini-2025-04-14",
      binding: {
        owner: `u-${"a".repeat(32)}`,
        access: "pydantic-ai",
        model: "openai:gpt-4.1-mini-2025-04-14",
        endpoint: "https://api.openai.com/v1",
        credential_fingerprint: "b".repeat(64),
      },
      requests: 1,
      total_tokens: 100,
      output_tokens: 10,
      timeout_seconds: 10,
      message_cap_usd: "1",
      session_cap_usd: "2",
      owner_cap_usd: "3",
      allowed_tools: {},
      allowed_skill_tools: [],
    };
    const action = {
      ...reviewChat.actions[0],
      operation: "approve-model-grant",
      status: "pending",
      arguments: { session_id: sessionId, request_id: "policy-one", review },
    };
    const chat = { ...reviewChat, actions: [action] };
    const confirmed = { ...chat, actions: [{ ...action, status: "done" }] };
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/system/runner/chat/show": chat,
      "/api/heinzel/model-policy": {
        session_id: sessionId,
        status: "proposed",
        billing: "api-priced",
        proposal: review,
      },
      "/api/system/runner/chat/confirm": confirmed,
    });
    renderAt(`/heinzel?chat=${sessionId}&agent-chat=${chat.id}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    const card = within(await panel.findByRole("region", { name: "Model policy review" }));
    expect(card.getByText(/not a provider account/)).toBeInTheDocument();
    expect(calls.filter((request) => request.method === "POST")).toHaveLength(0);
    fireEvent.click(card.getByRole("button", { name: "Confirm model policy" }));
    await waitFor(() => expect(calls.filter((request) => request.method === "POST")).toHaveLength(1));
    const post = calls.find((request) => request.method === "POST");
    expect(new URL(post?.url ?? "").pathname).toBe("/api/system/runner/chat/confirm");
    await waitFor(() => expect(panel.queryByRole("region", { name: "Model policy review" })).not.toBeInTheDocument());
  });

  it.each(["binding", "session"])("does not confirm if the reviewed %s changed", async (changedField) => {
    const review = {
      request_id: "policy-one",
      revision: 1,
      access: "pydantic-ai",
      model: "openai:gpt-4.1-mini-2025-04-14",
      binding: {
        owner: `u-${"a".repeat(32)}`,
        access: "pydantic-ai",
        model: "openai:gpt-4.1-mini-2025-04-14",
        endpoint: "https://api.openai.com/v1",
        credential_fingerprint: "b".repeat(64),
      },
      allowed_tools: {},
      allowed_skill_tools: [],
    };
    const action = {
      ...reviewChat.actions[0],
      operation: "approve-model-grant",
      status: "pending",
      arguments: { session_id: sessionId, request_id: "policy-one", review },
    };
    const chat = { ...reviewChat, actions: [action] };
    const changed = { ...review, binding: { ...review.binding, credential_fingerprint: "c".repeat(64) } };
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/system/runner/chat/show": chat,
      "/api/heinzel/model-policy": {
        session_id: changedField === "session" ? "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW" : sessionId,
        status: "proposed",
        billing: "api-priced",
        proposal: changedField === "binding" ? changed : review,
      },
    });
    renderAt(`/heinzel?chat=${sessionId}&agent-chat=${chat.id}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    const card = within(await panel.findByRole("region", { name: "Model policy review" }));
    fireEvent.click(card.getByRole("button", { name: "Confirm model policy" }));
    await waitFor(() =>
      expect(calls.some((request) => new URL(request.url).pathname === "/api/heinzel/model-policy")).toBe(true),
    );
    await waitFor(() => expect(panel.getAllByRole("alert").length).toBeGreaterThan(0));
    expect(calls.filter((request) => request.method === "POST")).toHaveLength(0);
  });

  it("does not show another agent's policy action in an otherwise bound chat", async () => {
    const chat = {
      ...reviewChat,
      actions: [
        {
          ...reviewChat.actions[0],
          operation: "approve-model-grant",
          status: "pending",
          arguments: {
            session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW",
            request_id: "foreign",
            review: { request_id: "foreign" },
          },
        },
      ],
    };
    mockApi({ ...shell, "/api/heinzel/session": snapshot, "/api/system/runner/chat/show": chat });
    renderAt(`/heinzel?chat=${sessionId}&agent-chat=${chat.id}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    await panel.findByText("Hello");
    await waitFor(() => expect(panel.queryByRole("region", { name: "Model policy review" })).not.toBeInTheDocument());
  });

  it("calls only what waits after the newest reply queued, never an answered message", async () => {
    const said = (seq: number, role: string, text: string) => ({
      id: `m${seq}`,
      seq,
      role,
      text,
      status: role === "user" ? "pending" : "completed", // as the record keeps it, answered or not
    });
    const answered = [said(1, "user", "Hello"), said(2, "assistant", "Hi"), said(3, "user", "And today?")];
    let messages = [...answered, said(4, "assistant", "Three meetings")];
    mockApi({ ...shell, "/api/heinzel/session": () => ({ ...snapshot, messages }) });
    const first = renderAt(`/heinzel?chat=${sessionId}`);
    expect(await screen.findByText("Three meetings")).toBeInTheDocument();
    expect(screen.queryByText(/^Queued/)).not.toBeInTheDocument();
    first.unmount();
    messages = [...answered, said(4, "user", "One more")];
    renderAt(`/heinzel?chat=${sessionId}`);
    expect(await screen.findByText("One more")).toBeInTheDocument();
    expect(screen.getAllByText(/^Queued/)).toHaveLength(1);
  });

  describe("a chat of more messages than one page", () => {
    const said = (seq: number) => ({
      id: `m${seq}`,
      seq,
      role: seq % 2 ? "user" : "assistant",
      text: seq % 2 ? `Question ${(seq + 1) / 2}` : `Answer ${seq / 2}`,
      status: seq % 2 ? "pending" : "completed",
    });
    const span = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, at) => said(from + at));
    /** hz as it is: the newest messages without a cursor, and the ones before them with it. */
    const hz = (page: (cursor: string | null) => object) => ({
      ...shell,
      "/api/heinzel/session": (request: Request) => page(new URL(request.url).searchParams.get("cursor")),
    });
    const shownIn = (panel: HTMLElement) =>
      [...panel.querySelectorAll("[data-message-speaker]")].map((row) => Number(row.id.replace("message-", "")));

    it("opens at its end and reads back above it, and what was read back stays when an answer comes", async () => {
      const client = queryClient();
      let last = 10;
      const { calls } = mockApi(
        hz((cursor) =>
          cursor === "before-7"
            ? { ...snapshot, messages: span(3, 6), earlier_cursor: "before-3", has_more: true, next_cursor: "after-6" }
            : cursor === "before-3"
              ? { ...snapshot, messages: span(1, 2), earlier_cursor: null, has_more: true, next_cursor: "after-2" }
              : { ...snapshot, messages: span(last - 3, last), earlier_cursor: `before-${last - 3}` },
        ),
      );
      sessionStorage.setItem("hz.token", "test-token");
      const router = createMemoryRouter(routes, { initialEntries: [`/heinzel?chat=${sessionId}`] });
      render(
        <Providers client={client}>
          <RouterProvider router={router} />
        </Providers>,
      );
      const chat = await screen.findByRole("complementary", { name: "Chat" });
      const panel = within(chat);
      expect(await panel.findByText("Answer 5")).toBeInTheDocument();
      expect(shownIn(chat)).toEqual([7, 8, 9, 10]);
      fireEvent.click(panel.getByRole("button", { name: "Older messages" }));
      expect(await panel.findByText("Question 2")).toBeInTheDocument();
      expect(shownIn(chat)).toEqual([3, 4, 5, 6, 7, 8, 9, 10]);
      // A question and its answer come: hz's newest page has moved on, and nothing that was read is lost.
      last = 12;
      await act(async () => {
        await client.invalidateQueries({ queryKey: ["heinzel", "session"] });
      });
      await waitFor(() => expect(shownIn(chat)).toEqual([3, 4, 5, 6, 7, 8, 9, 10, 11, 12]));
      fireEvent.click(panel.getByRole("button", { name: "Older messages" }));
      await waitFor(() => expect(shownIn(chat)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]));
      expect(panel.queryByRole("button", { name: "Older messages" })).not.toBeInTheDocument();
      await expectAccessible(chat);
      expect(calls.filter((request) => new URL(request.url).searchParams.get("cursor") === "before-7")).toHaveLength(1);
    });

    it("says when older messages did not come, and asks for the same ones again", async () => {
      let attempts = 0;
      const { calls } = mockApi(
        hz((cursor) => {
          if (cursor !== "before-5") return { ...snapshot, messages: span(5, 6), earlier_cursor: "before-5" };
          attempts += 1;
          return attempts === 1
            ? { status: 503, body: { error: "History unavailable" } }
            : { ...snapshot, messages: span(3, 4), earlier_cursor: null };
        }),
      );
      renderAt(`/heinzel?chat=${sessionId}`);
      const chat = await screen.findByRole("complementary", { name: "Chat" });
      const panel = within(chat);
      fireEvent.click(await panel.findByRole("button", { name: "Older messages" }));
      expect(await panel.findByText("These messages could not be loaded.")).toBeInTheDocument();
      expect(shownIn(chat)).toEqual([5, 6]);
      fireEvent.click(panel.getByRole("button", { name: "Try again" }));
      expect(await panel.findByText("Question 2")).toBeInTheDocument();
      expect(shownIn(chat)).toEqual([3, 4, 5, 6]);
      expect(panel.queryByText("These messages could not be loaded.")).not.toBeInTheDocument();
      expect(panel.queryByRole("button", { name: "Older messages" })).not.toBeInTheDocument();
      expect(calls.filter((request) => new URL(request.url).searchParams.get("cursor") === "before-5")).toHaveLength(2);
    });
  });

  it("keeps one artifact and skill section across repeated session refreshes", async () => {
    const client = queryClient();
    mockApi({
      "/api/heinzel/session": snapshot,
      "/api/heinzel/personal-artifacts": {
        session_id: sessionId,
        artifacts: [
          {
            session_id: sessionId,
            request_id: "file-1",
            provider: "google",
            kind: "document",
            ref: "https://docs.google.com/document/d/abcdefghijk/edit",
            provenance: "principal-submitted",
          },
        ],
      },
    });
    const page = { path: "/heinzel/:id", element: <HeinzelPage /> };
    const router = createMemoryRouter([{ element: <InsideAround />, children: [page] }], {
      initialEntries: [`/heinzel/${sessionId}?inside=done`],
    });
    render(
      <Providers client={client}>
        <RouterProvider router={router} />
      </Providers>,
    );
    await openRecords();
    expect(await screen.findByRole("heading", { name: "Associated files" })).toBeInTheDocument();
    for (let refresh = 0; refresh < 3; refresh++) {
      await act(async () => {
        await client.invalidateQueries({ queryKey: ["heinzel", "session", sessionId] });
      });
    }
    expect(screen.getAllByRole("heading", { name: "Associated files" })).toHaveLength(1);
    expect(screen.getAllByText("Skill draft", { exact: true })).toHaveLength(1);
  });

  it.each([null, "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW"])(
    "does not display or send to a linked conversation with binding %s",
    async (binding) => {
      const linked = {
        ...reviewChat,
        personal_session_id: binding,
        messages: [{ role: "assistant", text: "Another agent's private conversation" }],
      };
      const { calls } = mockApi({
        ...shell,
        "/api/heinzel/session": snapshot,
        "/api/system/runner/chat/show": linked,
      });
      renderAt(`/heinzel?chat=${sessionId}&agent-chat=${linked.id}&approval-chat=${linked.id}`);
      const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
      const box = await panel.findByLabelText(/^Message /);
      fireEvent.change(box, { target: { value: "Keep this with the selected agent" } });
      await waitFor(() => expect(panel.getByRole("button", { name: "Send" })).toBeDisabled());
      fireEvent.submit(box.closest("form") as HTMLFormElement);
      await waitFor(() => expect(panel.getAllByRole("alert").length).toBeGreaterThan(0));
      expect(panel.queryByText("Another agent's private conversation")).not.toBeInTheDocument();
      expect(panel.queryByRole("button", { name: "Do it" })).not.toBeInTheDocument();
      expect(calls.some((request) => request.method === "POST")).toBe(false);
      expect(box).toHaveValue("Keep this with the selected agent");
    },
  );

  it("does not render another agent's cached conversation while its link is being checked", async () => {
    const client = queryClient();
    client.setQueryData(["system", "runner", "chat", "show", reviewChat.id], {
      ...reviewChat,
      personal_session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW",
      messages: [{ role: "assistant", text: "Cached private conversation" }],
    });
    mockApi({ ...shell, "/api/heinzel/session": snapshot });
    const router = createMemoryRouter(
      [{ path: "/", element: <DurableSession sessionId={sessionId} onClose={() => {}} /> }],
      { initialEntries: [`/?agent-chat=${reviewChat.id}`] },
    );
    render(
      <Providers client={client}>
        <RouterProvider router={router} />
      </Providers>,
    );
    expect(screen.queryByText("Cached private conversation")).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeDisabled());
  });

  it("recovers an interrupted proposal without replaying it", async () => {
    const action = {
      id: "a1",
      tool: "heinzel_propose_check_in",
      module: "heinzel",
      operation: "propose-check-in",
      command: "hz heinzel propose-check-in",
      arguments: { session_id: sessionId, request_id: "proposal-request", timezone: "Europe/Berlin" },
      status: "running",
      mcp_authorized: false,
    };
    const interruptedChat = {
      id: "abcdef0123456789",
      personal_session_id: sessionId,
      title: "Check-in conversation",
      context: { kind: "check-in", ref: sessionId, request_id: "open-request", timezone: "Europe/Berlin" },
      messages: [],
      actions: [action],
      costs: { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2 },
    };
    const uncertainChat = {
      ...interruptedChat,
      actions: [
        {
          ...action,
          status: "uncertain",
          result: "The proposal outcome is unknown. It was not repeated.",
        },
      ],
    };
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: null },
      "/api/system/runner/chat/show": interruptedChat,
      "/api/system/runner/chat/recover": uncertainChat,
    });
    renderAt(`/heinzel?chat=${sessionId}&agent-chat=${interruptedChat.id}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    fireEvent.click(await panel.findByRole("button", { name: "Check proposal outcome without rerunning" }));
    expect(await panel.findByText(/proposal outcome is unknown/i)).toBeInTheDocument();
    await lookInside("Customize", "Look in on this chat every five minutes");
    expect(panel.getByRole("button", { name: "Propose check-in schedule" })).toBeDisabled();
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/chat/confirm"))).toBe(false);
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/heinzel/propose-check-in"))).toBe(false);
  });

  it("reconciles a lost proposal-confirmation acknowledgement from the saved chat", async () => {
    let stored = { ...snapshot, schedule: null as null | typeof proposedSchedule };
    let confirmed = false;
    const pendingChat = {
      id: "abcdef0123456789",
      personal_session_id: sessionId,
      title: "Check-in conversation",
      context: { kind: "check-in", ref: sessionId, request_id: "open-request", timezone: "Europe/Berlin" },
      messages: [],
      actions: [
        {
          id: "a1",
          tool: "heinzel_propose_check_in",
          module: "heinzel",
          operation: "propose-check-in",
          command: "hz heinzel propose-check-in",
          arguments: { session_id: sessionId, request_id: "proposal-request", timezone: "Europe/Berlin" },
          status: "pending",
          mcp_authorized: false,
        },
      ],
      costs: { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2 },
    };
    const doneChat = {
      ...pendingChat,
      actions: [{ ...pendingChat.actions[0], status: "done", result: "The schedule proposal was saved." }],
    };
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": () => stored,
      "/api/system/runner/chat/show": () => (confirmed ? doneChat : pendingChat),
      "/api/system/runner/chat/confirm": () => {
        confirmed = true;
        stored = { ...stored, schedule: proposedSchedule };
        return { status: 503, body: { detail: "acknowledgement lost" } };
      },
    });
    renderAt(`/heinzel?chat=${sessionId}&agent-chat=${pendingChat.id}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    fireEvent.click(await panel.findByRole("button", { name: "Do it" }));
    await waitFor(() => expect(panel.getByText("proposed")).toBeInTheDocument());
    expect(calls.filter((request) => new URL(request.url).pathname.endsWith("/chat/confirm"))).toHaveLength(1);
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/propose-schedule-control"))).toBe(false);
  });

  it.each([
    "Please do not check in every five minutes.",
    "Do not notify me every five minutes.",
    "What does ‘check in every five minutes’ mean?",
    "Could you check in every five minutes?",
    "Can you send me a notification every five minutes?",
    "Please check in every ten minutes.",
    "Please check in every five minutes and pause the schedule.",
    "Send me a notification every five minutes unless I say otherwise.",
    "Example: check in every five minutes.",
  ])("does not stage a schedule from non-unambiguous request %s", async (message) => {
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: null },
      "/api/heinzel/chat": async (request: Request) => {
        const body = await request.json();
        return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 1 };
      },
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    fireEvent.change(await panel.findByLabelText(/^Message /), {
      target: { value: message },
    });
    fireEvent.click(panel.getByRole("button", { name: "Send" }));
    await waitFor(() =>
      expect(calls.some((request) => new URL(request.url).pathname === "/api/heinzel/chat")).toBe(true),
    );
    expect(calls.some((request) => new URL(request.url).pathname === "/api/heinzel/propose-check-in")).toBe(false);
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/propose-schedule-control"))).toBe(false);
  });

  it("opens the owned durable session in the chat panel even when it was closed", async () => {
    localStorage.setItem("hz.chat.open", "false");
    const { calls } = mockApi({ ...shell, "/api/heinzel/session": snapshot });
    const { container } = renderAt(`/heinzel?chat=${sessionId}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await panel.findByRole("heading", { name: "Personal helper" })).toBeInTheDocument();
    expect(panel.getByText("Hello")).toBeInTheDocument();
    expect(panel.getByLabelText(/^Message /)).toHaveAttribute("placeholder", "Message Personal helper");
    expect(calls.some((request) => new URL(request.url).pathname === "/api/system/runner/chat/show")).toBe(false);
    expect(calls.some((request) => new URL(request.url).searchParams.get("session_id") === sessionId)).toBe(true);
    await expectAccessible(container);
  });

  it("sends any sentence to the selected agent and shows only persisted reply and proposal", async () => {
    const sentence = "Keep my workspace notes current";
    let current: { session_id: string; name: string; messages: object[]; contracts: object[] } = {
      ...snapshot,
      contracts: [],
    };
    let proposal: object | null = null;
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": () => current,
      "/api/heinzel/latest-scheduled-agent-proposal": () => proposal,
      "/api/heinzel/chat": async (request: Request) => {
        const body = await request.json();
        return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 2 };
      },
      "/api/heinzel/answer-chat": async (request: Request) => {
        const body = await request.json();
        proposal = {
          session_id: sessionId,
          request_id: "proposal-one",
          revision: 1,
          contract: "Use the user's context.",
          max_usd: null,
          timeout_seconds: 30,
          permitted_tools: [],
          status: "proposed",
          preview_sha256: "b".repeat(64),
        };
        current = {
          ...current,
          messages: [
            ...snapshot.messages,
            { id: body.request_id, seq: 2, role: "user", text: sentence, status: "pending" },
            {
              id: "answer",
              seq: 3,
              role: "assistant",
              text: "Here are the proposed terms.",
              status: "completed",
              billing: "plan",
              cost_usd: null,
            },
          ],
          contracts: [
            {
              id: "terms",
              version: 1,
              sha256: "a".repeat(64),
              status: "proposed",
              title: "Workspace notes",
              text: "Keep notes current.",
              created_at: "2026-10-30T00:00:00Z",
            },
          ],
        };
        return {
          session_id: sessionId,
          request_id: body.request_id,
          message: {
            id: "answer",
            seq: 3,
            role: "assistant",
            text: "Here are the proposed terms.",
            status: "completed",
          },
        };
      },
    });
    renderAt(`/heinzel/${sessionId}?chat=${sessionId}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    fireEvent.change(await panel.findByLabelText(/^Message /), { target: { value: sentence } });
    fireEvent.click(panel.getByRole("button", { name: "Send" }));
    expect(await panel.findByText("Here are the proposed terms.")).toBeInTheDocument();
    // Closed, what is about the answer reads nothing and speaks of no money.
    expect(panel.getByText("About this answer")).toBeInTheDocument();
    expect(panel.queryByText(/cost|worth|plan covers/i, { selector: "[data-cost]" })).toBeNull();
    await openRecords();
    expect(await screen.findByText(/Contract v1: proposed/)).toBeInTheDocument();
    expect(screen.getByText("Keep notes current.")).toBeInTheDocument();
    const proposed = within(await screen.findByRole("region", { name: "Proposed Heinzel terms" }));
    expect(proposed.getByText("Revision 1 · proposed terms")).toBeInTheDocument();
    expect(proposed.getByText(/Subscription plan · cost unknown/)).toBeInTheDocument();
    expect(proposed.getByText("Use the user's context.")).toBeInTheDocument();
    expect(proposed.getByText(/does not activate the Heinzel/)).toBeInTheDocument();
    expect(calls.some((request) => new URL(request.url).pathname.includes("open-check-in"))).toBe(false);
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/confirm"))).toBe(false);
  });

  it.each([false, true])("reviews exact agent terms through explicit confirmation (changed: %s)", async (changed) => {
    const proposal = {
      session_id: sessionId,
      request_id: "terms-one",
      revision: 1,
      contract: "Prepare a draft from my context.",
      max_usd: null,
      timeout_seconds: 30,
      permitted_tools: [],
      status: "proposed",
      preview_sha256: "b".repeat(64),
    };
    const action = {
      ...reviewChat.actions[0],
      operation: "accept-agent-contract",
      arguments: { session_id: sessionId, request_id: proposal.request_id, review: proposal },
    };
    const contractChat = { ...reviewChat, actions: [action] };
    let reads = 0;
    let accepted = false;
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/heinzel/latest-scheduled-agent-proposal": proposal,
      "/api/heinzel/agent-contract-review": () => ({
        proposal: changed && ++reads > 1 ? { ...proposal, contract: "Different terms" } : proposal,
        accepted,
      }),
      "/api/system/runner/chat/propose-agent-contract": contractChat,
      "/api/system/runner/chat/show": contractChat,
      "/api/system/runner/chat/confirm": () => {
        accepted = true;
        return { ...contractChat, actions: [{ ...action, status: "done" }] };
      },
    });
    renderAt(`/heinzel/${sessionId}?chat=${sessionId}`);
    await openRecords();
    const reviewButton = await screen.findByRole("button", { name: "Review these terms" });
    await waitFor(() => expect(reviewButton).toBeEnabled());
    fireEvent.click(reviewButton);
    expect(await screen.findByRole("heading", { name: "Review Heinzel terms" })).toBeInTheDocument();
    expect(calls.filter((request) => new URL(request.url).pathname.endsWith("/confirm"))).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Do it" }));
    if (changed) {
      expect(await screen.findByText(/review could not be confirmed/i)).toBeInTheDocument();
      expect(calls.filter((request) => new URL(request.url).pathname.endsWith("/confirm"))).toHaveLength(0);
    } else {
      expect(await screen.findByText("These exact terms were accepted.")).toBeInTheDocument();
      expect(calls.filter((request) => new URL(request.url).pathname.endsWith("/confirm"))).toHaveLength(1);
    }
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/propose-schedule-control"))).toBe(false);
  });

  it("attaches recorded events only to the exact reply", async () => {
    const events = Array.from({ length: 100 }, (_, index) => ({
      seq: index + 10,
      at: "2026-10-30T00:00:00Z",
      turn_id: index === 99 ? "matching-turn" : "other-turn",
      tool: index === 99 ? "example:matching" : `example:other-${index}`,
      status: index === 99 ? "denied" : "requested",
    }));
    mockApi({
      ...shell,
      "/api/heinzel/session": {
        ...snapshot,
        messages: [
          {
            id: "reply",
            seq: 2,
            role: "assistant",
            turn_id: "matching-turn",
            text: "A recorded answer",
            status: "completed",
          },
          {
            id: "another",
            seq: 3,
            role: "assistant",
            turn_id: "different-turn",
            text: "Another answer",
            status: "completed",
          },
        ],
      },
      "/api/heinzel/tool-activity": (request: Request) => ({
        session_id: sessionId,
        items: events.slice(-Number(new URL(request.url).searchParams.get("limit"))),
      }),
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const answer = (await screen.findByText("A recorded answer")).closest<HTMLElement>("[data-message-speaker]");
    if (!answer) throw new Error("Missing answer");
    fireEvent.click(within(answer).getByText("About this answer"));
    const attached = await within(answer).findByText(/Tool activity for this reply/);
    fireEvent.click(attached);
    expect(within(answer).getByText("example:matching · denied")).toBeVisible();
    expect(within(answer).queryByText(/example:other/)).not.toBeInTheDocument();
  });

  it("keeps everything but the answer's own line out of the chat, one press away inside the Heinzel", async () => {
    mockApi({
      ...shell,
      "/api/heinzel/session": {
        ...snapshot,
        messages: [
          {
            id: "r",
            seq: 2,
            role: "assistant",
            turn_id: "turn-1",
            text: "Done",
            steps: 3,
            seconds: 192,
            status: "completed",
          },
        ],
      },
      "/api/system/runner/chat/heinzel-actions": () => [],
      ...dataRights(sessionId),
      "/api/heinzel/tool-activity": {
        session_id: sessionId,
        items: [{ seq: 3, at: "2026-10-30T00:00:00Z", turn_id: "turn-1", tool: "example:read", status: "completed" }],
      },
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const user = userEvent.setup();
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    const row = (await panel.findByText("About this answer")).closest("[data-message-speaker]");
    let below = "";
    for (let next = row?.nextElementSibling; next; next = next.nextElementSibling) below += next.textContent;
    expect(below).toBe("");
    expect(panel.queryByText(/tool activity|check-in|What the tools did/i)).toBeNull();
    // The check-in opens where a running one stands, and goes again.
    await lookInside("Customize", "Look in on this chat every five minutes");
    const card = panel.getByRole("region", { name: "Five-minute check-in" });
    expect(card).toHaveFocus();
    expect(within(card).getByRole("button", { name: "Propose check-in schedule" })).toBeEnabled();
    await expectAccessible(document.body);
    await user.click(within(card).getByRole("button", { name: "Close the check-in" }));
    expect(panel.queryByRole("region", { name: "Five-minute check-in" })).toBeNull();
    expect(panel.getByRole("button", { name: "Look inside" })).toHaveFocus();
  });

  it.each(["active", "paused", "proposed"])("leaves a check-in that is %s where it stands", async (status) => {
    mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: { ...proposedSchedule, status } },
      "/api/heinzel/tool-activity": { session_id: sessionId, items: [] },
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const card = within(await screen.findByRole("region", { name: "Five-minute check-in" }));
    expect(card.getByText(status)).toBeInTheDocument();
    expect(card.queryByRole("button", { name: "Close the check-in" })).toBeNull();
    const inside = within(await openInside("Customize"));
    expect(await inside.findByRole("button", { name: "Retire Personal helper" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Look in on this chat every five minutes" })).not.toBeInTheDocument();
  });

  it("does not display tool activity from a different session", async () => {
    const answered = { id: "r", seq: 2, role: "assistant", turn_id: "turn-1", text: "Done", steps: 1, seconds: 2 };
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, messages: [answered] },
      "/api/heinzel/tool-activity": {
        session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW",
        items: [{ seq: 10, at: "2026-10-30T00:00:00Z", turn_id: "turn-1", tool: "private:read", status: "completed" }],
      },
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    fireEvent.click(await panel.findByText("About this answer"));
    await waitFor(() => expect(calls.some(({ url }) => url.includes("/tool-activity"))).toBe(true));
    expect(panel.queryByText(/private:read|Tool activity/)).not.toBeInTheDocument();
  });

  it("shows private exact-result comparisons only beside their actual turn", async () => {
    const turn = `interactive-${"a".repeat(64)}`;
    const other = `interactive-${"b".repeat(64)}`;
    mockApi({
      ...shell,
      "/api/heinzel/session": {
        ...snapshot,
        messages: [{ id: "reply", seq: 1, role: "assistant", turn_id: turn, text: "Recorded answer" }],
      },
      "/api/heinzel/input-snapshot-history": {
        session_id: sessionId,
        items: [
          { seq: 4, at: "2026-10-30T00:00:00Z", turn_id: turn, status: "first", digest: "private-fingerprint" },
          { seq: 5, at: "2026-10-30T00:00:01Z", turn_id: other, status: "unchanged" },
        ],
      },
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const answer = (await screen.findByText("Recorded answer")).closest<HTMLElement>("[data-message-speaker]");
    if (!answer) throw new Error("Missing answer");
    fireEvent.click(await within(answer).findByText("About this answer"));
    expect(await within(answer).findByText("Approved read: first recorded result.")).toBeInTheDocument();
    await lookInside("Done", "For programmers");
    expect(await screen.findByText(/Read without a visible reply: same exact result/)).toBeInTheDocument();
    expect(screen.getByText(/not event deduplication or complete history/)).toBeInTheDocument();
    expect(screen.queryByText(/private-fingerprint/)).not.toBeInTheDocument();
  });

  it("refuses input comparisons from another session", async () => {
    mockApi({
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/heinzel/input-snapshot-history": {
        session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW",
        items: [{ seq: 4, at: "2026-10-30T00:00:00Z", turn_id: `interactive-${"a".repeat(64)}`, status: "first" }],
      },
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    await lookInside("Done", "For programmers");
    expect(await screen.findByText("Input comparison history is unavailable.")).toBeInTheDocument();
    expect(screen.queryByText(/first recorded result/)).not.toBeInTheDocument();
  });

  it("tells the phone only the accepted turn ids, even when the Live Activity fails", async ({ onTestFinished }) => {
    const checkTurn = vi.fn().mockRejectedValue(new Error("No activity"));
    vi.stubGlobal("heinzelDesktop", { mobileWorkspace: true, checkTurn });
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });
    let id = "";
    mockApi({
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/heinzel/chat": async (request: Request) => {
        expect(checkTurn).not.toHaveBeenCalled();
        id = (await request.json()).request_id;
        return { session_id: sessionId, request_id: id, disposition: "queued", inbox_position: 1 };
      },
      "/api/heinzel/answer-chat": () => {
        expect(checkTurn.mock.calls).toEqual([[sessionId, id]]);
        return { session_id: sessionId, request_id: id, message: { id: "answer", seq: 3, role: "assistant" } };
      },
    });
    expect(queueDurableSend(sessionId, "A private request", "typed")).toBe("queued");
    renderAt(`/heinzel?chat=${sessionId}`);
    await waitFor(() =>
      expect(checkTurn.mock.calls).toEqual([
        [sessionId, id],
        [sessionId, id],
      ]),
    );
    expect(id).toBeTruthy();
  });

  it("sends a Shortcut's or link's text at once, exactly once (ADR 0170)", async () => {
    const accepted: Array<{ message: string; request_id: string }> = [];
    mockApi({
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/heinzel/chat": async (request: Request) => {
        const body = await request.json();
        accepted.push(body);
        return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 1 };
      },
      "/api/heinzel/answer-chat": async (request: Request) => {
        const body = await request.json();
        return {
          session_id: sessionId,
          request_id: body.request_id,
          message: { id: "answer", seq: 3, role: "assistant" },
        };
      },
    });
    expect(queueDurableSend(sessionId, "What is on today?", "link")).toBe("queued");
    renderAt(`/heinzel?chat=${sessionId}`);
    await waitFor(() => expect(accepted.map((body) => body.message)).toEqual(["What is on today?"]));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(accepted).toHaveLength(1);
    // Anybody can write a link, so hz hears that nobody typed this here (ADR 0198).
    expect(accepted[0]?.request_id).toMatch(/^link-/);
  });

  it("preserves an accepted message across a lost answer and retries only its exact request", async () => {
    const accepted: Array<{ request_id: string }> = [];
    const turns: unknown[] = [];
    const apiAnswers = {
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/heinzel/chat": async (request: Request) => {
        const body = await request.json();
        accepted.push(body);
        return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 2 };
      },
      "/api/heinzel/chat-turn-state": (request: Request) => ({
        session_id: sessionId,
        request_id: new URL(request.url).searchParams.get("request_id"),
        status: "pending",
      }),
      "/api/heinzel/answer-chat": async (request: Request) => {
        const body = await request.json();
        turns.push(body);
        if (turns.length === 1) return { status: 503, body: { error: "uncertain" } };
        return {
          session_id: sessionId,
          request_id: body.request_id,
          message: { id: "answer", seq: 3, role: "assistant" },
        };
      },
    };
    mockApi(apiAnswers);
    const first = renderAt(`/heinzel?chat=${sessionId}`);
    fireEvent.change(await screen.findByLabelText(/^Message /), { target: { value: "Review my notes" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText(/uncertain\./);
    expect(accepted).toHaveLength(1);
    expect(turns).toHaveLength(1);
    first.unmount();
    mockApi(apiAnswers);
    renderAt(`/heinzel?chat=${sessionId}`);
    // The message waits in its bubble: a turn that never began is asked for with the same request.
    const retry = await screen.findByRole("button", { name: "Try again" });
    await waitFor(() => expect(retry).toBeEnabled());
    fireEvent.click(retry);
    await waitFor(() => expect(turns).toHaveLength(2));
    expect(turns[1]).toEqual(turns[0]);
    expect(accepted).toHaveLength(1);
    await waitFor(() => expect(localStorage.getItem(`hz.durable.composer.${sessionId}`)).toBeNull());
  });

  it("keeps a reported usage limit across a reload, and leaves the turn though the acknowledgement gets lost", async () => {
    const turns: unknown[] = [];
    let abandoned = false;
    let resolutions = 0;
    const answers = {
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/heinzel/chat": async (request: Request) => {
        const body = await request.json();
        return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 2 };
      },
      "/api/heinzel/answer-chat": async (request: Request) => {
        turns.push(await request.json());
        return { status: 400, body: { code: "subscription_usage_limit", error: "redacted status" } };
      },
      "/api/heinzel/chat-turn-state": (request: Request) => ({
        session_id: sessionId,
        request_id: new URL(request.url).searchParams.get("request_id"),
        status: abandoned ? "abandoned" : "unresolved",
      }),
      "/api/heinzel/abandon-chat-turn": async (request: Request) => {
        const body = await request.json();
        expect(body).toMatchObject({ acknowledge_uncertain: true, expected_status: "unresolved" });
        resolutions += 1;
        abandoned = true;
        return { status: 503, body: { error: "acknowledgement lost" } };
      },
    };
    mockApi(answers);
    const first = renderAt(`/heinzel?chat=${sessionId}`);
    fireEvent.change(await screen.findByLabelText(/^Message /), { target: { value: "Check my notes" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText(/usage limit is reached/)).toBeInTheDocument();
    expect(screen.queryByText(/redacted status/)).not.toBeInTheDocument();
    expect(turns).toHaveLength(1);
    first.unmount();
    mockApi(answers);
    const second = renderAt(`/heinzel?chat=${sessionId}`);
    expect(await screen.findByText(/usage limit is reached/)).toBeInTheDocument();
    expect(turns).toHaveLength(1);
    expect(screen.getByLabelText(/^Message /)).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Leave it" }));
    await waitFor(() => expect(screen.getByLabelText(/^Message /)).toBeEnabled());
    expect(resolutions).toBe(1);
    expect(turns).toHaveLength(1);
    second.unmount();
    mockApi(answers);
    renderAt(`/heinzel?chat=${sessionId}`);
    await waitFor(() => expect(screen.getByLabelText(/^Message /)).toBeEnabled());
    expect(screen.queryByText(/usage limit is reached/)).not.toBeInTheDocument();
  });

  it("refuses a schedule listing from another personal session", async () => {
    mockApi({
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/heinzel/agent-schedules": { session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW", items: [], next_cursor: null },
    });
    renderAt(`/heinzel/${sessionId}?chat=${sessionId}`);
    await openRecords();
    fireEvent.click(await screen.findByText("Recurring Heinzel turns"));
    expect(await screen.findByText("Saved schedules are unavailable.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pause future turns" })).not.toBeInTheDocument();
  });

  it("keeps the exact recurring proposal across a lost acknowledgement and reload", async () => {
    const contract = {
      session_id: sessionId,
      request_id: "contract-one",
      revision: 1,
      based_on_revision: 0,
      contract: "Prepare a draft",
      max_usd: null,
      timeout_seconds: 30,
      permitted_tools: [],
      status: "proposed",
      preview_sha256: "b".repeat(64),
    };
    const attempts: Array<Record<string, unknown>> = [];
    const answers = {
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/heinzel/latest-scheduled-agent-proposal": contract,
      "/api/heinzel/agent-contract-review": { proposal: contract, accepted: true },
      "/api/heinzel/agent-schedules": { session_id: sessionId, items: [], next_cursor: null },
      "/api/heinzel/propose-agent-schedule": async (request: Request) => {
        const body = await request.json();
        attempts.push(body);
        if (attempts.length === 1) return { status: 503, body: { error: "lost" } };
        return {
          ...body,
          owner: `u-${"a".repeat(32)}`,
          contract_revision: 1,
          contract_sha256: contract.preview_sha256,
          access: "claude-code-subscription",
          access_fingerprint: "c".repeat(64),
          first_run: "current-slot-after-approval",
          status: "proposed",
        };
      },
    };
    const { calls } = mockApi(answers);
    const first = renderAt(`/heinzel/${sessionId}?chat=${sessionId}`);
    await openRecords();
    fireEvent.click(await screen.findByText("Recurring Heinzel turns"));
    const button = screen.getByRole("button", { name: "Propose recurring turns" });
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
    expect(await screen.findByText(/schedule request could not be confirmed/)).toBeInTheDocument();
    first.unmount();
    mockApi(answers);
    renderAt(`/heinzel/${sessionId}?chat=${sessionId}`);
    await openRecords();
    fireEvent.click(await screen.findByText("Recurring Heinzel turns"));
    fireEvent.click(screen.getByRole("button", { name: "Retry same proposal" }));
    await waitFor(() => expect(attempts).toHaveLength(2));
    expect(attempts[1]).toEqual(attempts[0]);
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/confirm"))).toBe(false);
  });

  it("lets an owner inspect and set aside an unstarted daemon occurrence", async () => {
    let abandoned = false;
    let posts = 0;
    mockApi({
      ...shell,
      "/api/heinzel/session": {
        ...snapshot,
        messages: [{ id: "wake", seq: 1, role: "user", origin: "daemon", text: "Wake", status: "pending" }],
      },
      "/api/heinzel/chat-turn-state": { session_id: sessionId, request_id: "wake", status: "pending" },
    });
    const originalFetch = globalThis.fetch;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (request: Request) => {
        const pathname = new URL(request.url).pathname;
        if (pathname === "/api/heinzel/chat-turn-state")
          return Response.json({
            session_id: sessionId,
            request_id: "wake",
            status: abandoned ? "abandoned" : "pending",
          });
        if (pathname === "/api/heinzel/abandon-chat-turn") {
          const body = await request.clone().json();
          expect(body.expected_status).toBe("pending");
          posts++;
          abandoned = true;
          return Response.json({ session_id: sessionId, request_id: "wake", status: "abandoned" });
        }
        return originalFetch(request);
      }),
    );
    renderAt(`/heinzel?chat=${sessionId}`);
    fireEvent.click(await screen.findByRole("button", { name: "Inspect background turn" }));
    expect(await screen.findByText(/No model work has been recorded as started/)).toBeInTheDocument();
    const action = screen.getByRole("button", { name: "Set aside this unstarted turn" });
    expect(action).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: /unstarted background turn will be set aside/ }));
    fireEvent.click(action);
    expect(await screen.findByText(/This turn was set aside/)).toBeInTheDocument();
    expect(posts).toBe(1);
  });

  it("identifies a daemon-origin message without presenting it as a user message", async () => {
    mockApi({
      ...shell,
      "/api/heinzel/session": {
        ...snapshot,
        messages: [{ id: "wake", seq: 1, role: "user", origin: "daemon", text: "Stored trigger", status: "pending" }],
      },
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const trigger = (await screen.findByText("Background service")).closest("[data-message-speaker]") as HTMLElement;
    expect(trigger).toHaveAttribute("data-message-speaker", "daemon");
    // A waiting message says so in words, never as the stored status.
    expect(trigger).toHaveTextContent("Queued");
    expect(trigger).not.toHaveTextContent("pending");
    expect(screen.queryByText("user:")).not.toBeInTheDocument();
  });

  it("retains the accepted request when an answer acknowledgement belongs to another session", async () => {
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/heinzel/chat": async (request: Request) => {
        const body = await request.json();
        return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 2 };
      },
      "/api/heinzel/answer-chat": async (request: Request) => {
        const body = await request.json();
        return {
          session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW",
          request_id: body.request_id,
          message: { id: "answer", seq: 3, role: "assistant", text: "Foreign answer" },
        };
      },
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    fireEvent.change(await panel.findByLabelText(/^Message /), { target: { value: "My private request" } });
    fireEvent.click(panel.getByRole("button", { name: "Send" }));
    expect(await panel.findByText(/Not answered/)).toBeInTheDocument();
    expect(panel.queryByText("Foreign answer")).not.toBeInTheDocument();
    expect(calls.filter((request) => new URL(request.url).pathname === "/api/heinzel/answer-chat")).toHaveLength(1);
    expect(keptMessages(sessionId)).toMatchObject([{ place: "pending", request: { accepted: true } }]);
  });

  it("queues a message and retries an uncertain acknowledgement with identical input", async () => {
    const sent: unknown[] = [];
    mockApi({
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/heinzel/chat": async (request: Request) => {
        const body = await request.json();
        sent.push(body);
        if (sent.length === 1) return { status: 503, body: { detail: "unknown" } };
        return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 2 };
      },
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const box = await screen.findByLabelText(/^Message /);
    fireEvent.change(box, { target: { value: "A follow-up" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const retry = await screen.findByRole("button", { name: "Try again" });
    expect(box).toBeDisabled();
    fireEvent.click(retry);
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]).toEqual(sent[0]);
    expect(sent[0]).toMatchObject({ session_id: sessionId, message: "A follow-up", when_busy: "follow_up" });
  });

  it("preserves unsent text for an update and restores it after the durable panel remounts", async () => {
    mockApi({ ...shell, "/api/heinzel/session": snapshot });
    const first = renderAt(`/heinzel?chat=${sessionId}`);
    const box = await screen.findByLabelText(/^Message /);
    fireEvent.change(box, { target: { value: "Keep this unsent request" } });
    expect(localStorage.getItem(`hz.durable.composer.${sessionId}`)).toContain("Keep this unsent request");
    expect(preserveUpdateWork).not.toThrow();
    first.unmount();

    mockApi({ ...shell, "/api/heinzel/session": snapshot });
    renderAt(`/heinzel?chat=${sessionId}`);
    expect(await screen.findByLabelText(/^Message /)).toHaveValue("Keep this unsent request");
    const chat = within(screen.getByRole("complementary", { name: "Chat" })); // the crew's page has a Send as well
    await waitFor(() => expect(chat.getByRole("button", { name: "Send" })).toBeEnabled());
  });

  it("blocks new work when saved composer state is unreadable until the person resolves it", async () => {
    localStorage.setItem(`hz.durable.composer.${sessionId}`, "not valid saved state");
    mockApi({ ...shell, "/api/heinzel/session": snapshot });
    renderAt(`/heinzel?chat=${sessionId}`);
    const box = await screen.findByLabelText(/^Message /);
    expect(await screen.findByRole("alert")).toHaveTextContent(/saved composer work.*could not be read/i);
    expect(box).toBeDisabled();
    expect(preserveUpdateWork).toThrow(/could not be preserved/);

    fireEvent.click(
      screen.getByRole("button", { name: "I reviewed the conversation; clear unreadable composer work" }),
    );
    expect(box).toBeEnabled();
    expect(localStorage.getItem(`hz.durable.composer.${sessionId}`)).toBeNull();
  });

  it("restores an uncertain request id after reload and retries the exact same request", async () => {
    const firstPayloads: unknown[] = [];
    mockApi({
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/heinzel/chat": async (request: Request) => {
        firstPayloads.push(await request.json());
        return { status: 503, body: { detail: "acknowledgement lost" } };
      },
    });
    const first = renderAt(`/heinzel?chat=${sessionId}`);
    fireEvent.change(await screen.findByLabelText(/^Message /), { target: { value: "A follow-up" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByRole("button", { name: "Try again" });
    expect(keptMessages(sessionId)).toMatchObject([{ place: "pending", request: { message: "A follow-up" } }]);
    expect(preserveUpdateWork).not.toThrow();
    first.unmount();

    const retriedPayloads: unknown[] = [];
    mockApi({
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/heinzel/chat": async (request: Request) => {
        retriedPayloads.push(await request.json());
        const body = retriedPayloads[0] as { request_id: string };
        return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 2 };
      },
      "/api/heinzel/answer-chat": async (request: Request) => {
        const body = await request.json();
        return {
          session_id: sessionId,
          request_id: body.request_id,
          message: { role: "assistant", id: "answer", seq: 3 },
        };
      },
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const retry = await screen.findByRole("button", { name: "Try again" });
    await waitFor(() => expect(retry).toBeEnabled());
    fireEvent.click(retry);
    await waitFor(() => expect(retriedPayloads).toHaveLength(1));
    expect(retriedPayloads[0]).toEqual(firstPayloads[0]);
    await waitFor(() => expect(localStorage.getItem(`hz.durable.composer.${sessionId}`)).toBeNull());
  });

  it.each([404, 422])(
    "keeps the runner message and request id after a pre-acceptance %s and reload",
    async (status) => {
      const agentChat = {
        id: "abcdef0123456789",
        personal_session_id: sessionId,
        title: "Check-in conversation",
        context: { kind: "check-in", ref: sessionId, request_id: "open-request", timezone: "Europe/Berlin" },
        messages: [],
        actions: [],
        costs: { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2 },
      };
      const completed = {
        ...agentChat,
        messages: [
          {
            role: "user",
            text: "Notify me every 5 minutes",
            request_id: "stable-runner-request",
            at: "2026-10-28T12:00:00Z",
            status: "completed",
          },
          {
            role: "assistant",
            text: "I prepared the schedule proposal for review.",
            request_id: "stable-runner-request",
            at: "2026-10-28T12:00:01Z",
            status: "completed",
          },
        ],
      };
      const { calls } = mockApi({
        ...shell,
        "/api/heinzel/session": { ...snapshot, schedule: null },
        "/api/system/runner/chat/open-check-in": agentChat,
        "/api/system/runner/chat/show": agentChat,
      });
      const originalFetch = globalThis.fetch;
      const requestIds: string[] = [];
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: Request) => {
          if (new URL(input.url).pathname === "/api/stream/system/runner/chat/send") {
            calls.push(input);
            requestIds.push(new URL(input.url).searchParams.get("request_id") ?? "");
            if (requestIds.length === 1) return Response.json({ detail: "runner unavailable" }, { status });
            return new Response(frame("result", { data: completed }), {
              headers: { "Content-Type": "text/event-stream" },
            });
          }
          return originalFetch(input);
        }),
      );

      const message = "Notify me every 5 minutes";
      localStorage.setItem(
        `hz.durable.composer.${sessionId}`,
        JSON.stringify({
          version: 1,
          session_id: sessionId,
          text: message,
          pending: null,
          agentPending: { request_id: "stable-runner-request", message },
          checkInRequest: null,
        }),
      );
      const first = renderAt(`/heinzel?chat=${sessionId}`);
      await screen.findByLabelText(/^Message /);
      await waitFor(() => expect(screen.getByRole("button", { name: "Retry the same message" })).toBeEnabled());
      fireEvent.click(screen.getByRole("button", { name: "Retry the same message" }));
      await screen.findByText(/configured agent runner could not answer/i);
      expect(await screen.findByLabelText(/^Message /)).toHaveValue(message);
      const saved = JSON.parse(localStorage.getItem(`hz.durable.composer.${sessionId}`) ?? "null");
      expect(saved.agentPending.message).toBe(message);
      const requestId = saved.agentPending.request_id;
      first.unmount();

      renderAt(`/heinzel?chat=${sessionId}&agent-chat=${agentChat.id}`);
      expect(await screen.findByLabelText(/^Message /)).toHaveValue(message);
      const retry = await screen.findByRole("button", { name: "Retry the same message" });
      await waitFor(() => expect(retry).toBeEnabled());
      fireEvent.click(retry);
      await waitFor(() => expect(requestIds).toHaveLength(2));
      expect(requestIds).toEqual([requestId, requestId]);
      expect(localStorage.getItem(`hz.durable.composer.${sessionId}`)).toBeNull();
    },
  );
  it("opens the durable conversation from a check-in notice", async () => {
    localStorage.setItem("hz.chat.open", "false");
    const notice = {
      id: "20261027T0900-ab12",
      kind: "heinzel",
      title: "Personal helper checked in",
      body: "Scheduled check-in",
      route: `/heinzel?chat=${sessionId}`,
      command: "hz heinzel sessions",
      key: "check-in",
      urgent: false,
      at: "2026-10-27T09:00:00Z",
      due: "2026-10-27T09:00:00Z",
      popup: true,
    };
    mockApi({
      ...shell,
      "/api/heinzel/session": snapshot,
      "/api/system/notify/list": { notices: [notice], waiting: 0, native: "local" },
    });
    renderAt("/doctor?panel=notifications");
    fireEvent.click(await screen.findByRole("button", { name: /Personal helper checked in/ }));
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await panel.findByRole("heading", { name: "Personal helper" })).toBeInTheDocument();
    expect(panel.getByText("Hello")).toBeInTheDocument();
  });

  it("proposes a schedule and confirms it through the existing chat approval boundary", async () => {
    let proposalCount = 0;
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: proposedSchedule },
      "/api/system/runner/chat/propose-schedule-control": (request: Request) => {
        proposalCount += 1;
        const url = new URL(request.url);
        expect(url.searchParams.get("durable_session")).toBe(sessionId);
        expect(url.searchParams.get("expected_revision")).toBe("1");
        expect(url.searchParams.get("expected_preview_hash")).toBe("a".repeat(64));
        return proposalCount === 1 ? { status: 503, body: { detail: "acknowledgement lost" } } : reviewChat;
      },
      "/api/system/runner/chat/show": reviewChat,
      "/api/system/runner/chat/confirm": (request: Request) => {
        const url = new URL(request.url);
        expect(url.searchParams.get("session")).toBe(reviewChat.id);
        expect(url.searchParams.get("action")).toBe("a1");
        return approvedChat;
      },
    });
    renderAt(`/heinzel?chat=${sessionId}&approval-request=review-request`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    // The schedule reads in words: no cron text and no preview hash in the chat.
    expect(await panel.findByText("proposed")).toBeInTheDocument();
    expect(panel.queryByText("*/5 * * * *", { exact: false })).not.toBeInTheDocument();
    expect(panel.queryByText("a".repeat(64), { exact: false })).not.toBeInTheDocument();
    fireEvent.click(panel.getByRole("button", { name: "Review activation in chat" }));
    expect(await panel.findByText(/The schedule request could not be confirmed/)).toBeInTheDocument();
    fireEvent.click(panel.getByRole("button", { name: "Review activation in chat" }));
    await waitFor(() =>
      expect(calls.some((request) => new URL(request.url).pathname.endsWith("/propose-schedule-control"))).toBe(true),
    );
    expect(await panel.findByRole("heading", { name: "Review this schedule change" })).toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Review activation in chat" })).not.toBeInTheDocument();
    fireEvent.click(panel.getByRole("button", { name: "Do it" }));
    await waitFor(() =>
      expect(calls.some((request) => new URL(request.url).pathname.endsWith("/chat/confirm"))).toBe(true),
    );
    expect(panel.queryByRole("button", { name: "Do it" })).not.toBeInTheDocument();
    const propose = calls.find((request) => new URL(request.url).pathname.endsWith("/propose-schedule-control"));
    expect(propose).toBeDefined();
    if (!propose) throw new Error("The schedule approval proposal was not sent");
    expect(new URL(propose.url).searchParams.get("action")).toBe("activate");
    const proposals = calls.filter((request) => new URL(request.url).pathname.endsWith("/propose-schedule-control"));
    expect(proposals).toHaveLength(2);
    const [firstProposal, secondProposal] = proposals;
    if (!firstProposal || !secondProposal) throw new Error("Both schedule review attempts must be recorded");
    expect(new URL(firstProposal.url).searchParams.get("request_id")).toBe("review-request");
    expect(new URL(secondProposal.url).searchParams.get("request_id")).toBe("review-request");
  });

  it("stages the exact edited draft, restores review on reload, and binds Confirm to the reviewing authority", async () => {
    const draftKey = "a".repeat(64);
    const requestId = "b".repeat(64);
    const otherSession = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
    const shareAction = {
      ...reviewChat.actions[0],
      id: "draft-share",
      module: "heinzel",
      operation: "share-draft-link",
      command: "Review the edited release draft",
      arguments: {
        session_id: sessionId,
        request_id: requestId,
        review: {
          session_id: sessionId,
          draft_key: draftKey,
          snapshot: {
            draft_key: draftKey,
            target: { reference: "https://example.invalid/document", revision: "revision-42", section: "Turing" },
            text: "The edited release note.",
          },
          channel: "publication",
          channel_target: { account: "owner-account", destination: "release-channel", scope: "post-link" },
          link_text: "https://example.invalid/document",
        },
      },
      status: "pending",
    };
    const chat = { ...reviewChat, actions: [shareAction] };
    const newRevision = "revision-new-authority";
    const newAction = {
      ...shareAction,
      id: "draft-share-new-authority",
      arguments: {
        ...shareAction.arguments,
        request_id: "c".repeat(64),
        review: {
          ...shareAction.arguments.review,
          snapshot: {
            ...shareAction.arguments.review.snapshot,
            target: { ...shareAction.arguments.review.snapshot.target, revision: newRevision },
            text: "The new authority’s release note.",
          },
        },
      },
    };
    const newChat = { ...chat, actions: [newAction] };
    let finishConfirmation: (() => void) | undefined;
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": (request: Request) => ({
        ...snapshot,
        session_id: new URL(request.url).searchParams.get("session_id"),
      }),
      "/api/heinzel/release-draft-activity": (request: Request) => {
        expect(new URL(request.url).searchParams.get("session_id")).toBe(sessionId);
        return [{ kind: "draft.append-acknowledged", draft_key: draftKey, at: "2026-11-07T01:00:00Z" }];
      },
      "/api/heinzel/prepare-release-draft-share": async (request: Request) => {
        expect(await request.json()).toEqual({ session_id: sessionId, draft_key: draftKey });
        return requestId;
      },
      "/api/system/runner/chat/propose-release-draft-share": async (request: Request) => {
        expect(await request.json()).toEqual({ durable_session: sessionId, request_id: requestId });
        return chat;
      },
      "/api/system/runner/chat/show": (request: Request) => {
        const bearer = request.headers.get("Authorization");
        if (bearer === "Bearer test-token") return chat;
        if (bearer === "Bearer replacement-token") return newChat;
        return { status: 403, body: { error: "Conversation is unavailable" } };
      },
      "/api/system/runner/chat/confirm": (request: Request) => {
        const query = new URL(request.url).searchParams;
        expect(request.headers.get("Authorization")).toBe("Bearer replacement-token");
        expect(query.get("session")).toBe(chat.id);
        expect(query.get("action")).toBe(newAction.id);
        return new Promise((resolve) => {
          finishConfirmation = () =>
            resolve({ ...newChat, messages: [{ role: "action", text: "Old authority’s late private response" }] });
        });
      },
    });
    const pendingPath = `/heinzel?chat=${sessionId}&agent-chat=${chat.id}`;
    const called = (suffix: string) => calls.filter((request) => new URL(request.url).pathname.endsWith(suffix));
    function renderDraftPath(path: string) {
      sessionStorage.setItem("hz.token", "test-token");
      const router = createMemoryRouter(routes, { initialEntries: [path] });
      const view = render(
        <Providers client={queryClient()}>
          <RouterProvider router={router} />
        </Providers>,
      );
      return { router, unmount: view.unmount };
    }
    const first = renderDraftPath(`/heinzel/${sessionId}?chat=${sessionId}`);
    await openRecords();
    fireEvent.click(await screen.findByText("Release draft activity"));
    fireEvent.click(await screen.findByRole("button", { name: "Review draft share" }));
    const heading = await screen.findByRole("heading", { name: "Review release draft share" });
    const review = heading.closest("section");
    if (!review) throw new Error("Missing release draft review");
    expect(within(review).getByText("revision-42")).toBeVisible();
    expect(within(review).getByText("release-channel")).toBeVisible();
    expect(within(review).getByText("The edited release note.")).toBeVisible();
    expect(first.router.state.location.search).toContain(`agent-chat=${chat.id}`);
    expect(called("/chat/confirm")).toHaveLength(0);
    first.unmount();

    const reload = renderDraftPath(pendingPath);
    expect(await screen.findByText("revision-42")).toBeVisible();
    expect(called("/propose-release-draft-share")).toHaveLength(1);
    expect(called("/chat/confirm")).toHaveLength(0);
    await act(async () => reload.router.navigate(`/heinzel?chat=${otherSession}&agent-chat=${chat.id}`));
    await waitFor(() => expect(screen.queryByText("revision-42")).not.toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "Do it" })).not.toBeInTheDocument();
    await act(async () => reload.router.navigate(pendingPath));
    const restored = await screen.findByRole("heading", { name: "Review release draft share" });
    const card = restored.closest("section");
    if (!card) throw new Error("Missing restored draft review");
    const staleConfirm = within(card).getByRole("button", { name: "Do it" });
    sessionStorage.setItem("hz.token", "replacement-token");
    fireEvent.click(staleConfirm);
    expect(called("/chat/confirm")).toHaveLength(0);
    act(() => window.dispatchEvent(new Event("storage")));
    expect(screen.queryByText("The edited release note.")).not.toBeInTheDocument();
    expect(await screen.findByText(newRevision)).toBeVisible();
    expect(
      called("/chat/show").some((request) => request.headers.get("Authorization") === "Bearer replacement-token"),
    ).toBe(true);
    expect(called("/chat/confirm")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Do it" }));
    await waitFor(() => expect(called("/chat/confirm")).toHaveLength(1));

    act(() => {
      sessionStorage.setItem("hz.token", "other-token");
      window.dispatchEvent(new Event("storage"));
    });
    expect(screen.queryByText("The new authority’s release note.")).not.toBeInTheDocument();
    await waitFor(() =>
      expect(
        called("/chat/show").some((request) => request.headers.get("Authorization") === "Bearer other-token"),
      ).toBe(true),
    );
    await act(async () => finishConfirmation?.());
    expect(screen.queryByText("Old authority’s late private response")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Do it" })).not.toBeInTheDocument();
    expect(called("/chat/confirm")).toHaveLength(1);
    expect(called("/share-draft-link")).toHaveLength(0);
  });

  it("starts a fresh exact-intent review after a person declines the previous proposal", async () => {
    const declinedChat = {
      ...reviewChat,
      actions: [{ ...reviewChat.actions[0], status: "declined" }],
    };
    const replacementChat = { ...reviewChat, id: "fedcba9876543210" };
    let proposalCount = 0;
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: proposedSchedule },
      "/api/system/runner/chat/propose-schedule-control": () => {
        proposalCount += 1;
        return proposalCount === 1 ? reviewChat : replacementChat;
      },
      "/api/system/runner/chat/decline": declinedChat,
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    fireEvent.click(await panel.findByRole("button", { name: "Review activation in chat" }));
    fireEvent.click(await panel.findByRole("button", { name: "Not now" }));
    fireEvent.click(await panel.findByRole("button", { name: "Review activation in chat" }));
    expect(await panel.findByRole("heading", { name: "Review this schedule change" })).toBeInTheDocument();
    const proposalCalls = calls.filter((request) =>
      new URL(request.url).pathname.endsWith("/propose-schedule-control"),
    );
    expect(proposalCalls).toHaveLength(2);
    const [firstProposal, secondProposal] = proposalCalls;
    if (!firstProposal || !secondProposal) throw new Error("The review proposals were not recorded");
    expect(new URL(firstProposal.url).searchParams.get("request_id")).not.toBe(
      new URL(secondProposal.url).searchParams.get("request_id"),
    );
  });

  it("withholds confirmation for a stale schedule review and lets the person discard it", async () => {
    const declinedChat = {
      ...reviewChat,
      actions: [{ ...reviewChat.actions[0], status: "declined" }],
    };
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": {
        ...snapshot,
        schedule: { ...proposedSchedule, revision: 2, preview_hash: "b".repeat(64) },
      },
      "/api/system/runner/chat/show": reviewChat,
      "/api/system/runner/chat/decline": declinedChat,
    });
    renderAt(`/heinzel?chat=${sessionId}&approval-chat=${reviewChat.id}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await panel.findByText(/schedule changed after this review was created/i)).toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Do it" })).not.toBeInTheDocument();
    fireEvent.click(panel.getByRole("button", { name: "Discard stale review" }));
    expect(await panel.findByRole("button", { name: "Review activation in chat" })).toBeInTheDocument();
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/chat/confirm"))).toBe(false);
  });

  it("restores the exact pending schedule approval after a page reload", async () => {
    mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: proposedSchedule },
      "/api/system/runner/chat/show": reviewChat,
    });
    renderAt(`/heinzel?chat=${sessionId}&approval-chat=${reviewChat.id}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await panel.findByRole("heading", { name: "Review this schedule change" })).toBeInTheDocument();
    expect(panel.getByRole("button", { name: "Do it" })).toBeInTheDocument();
  });

  it("lets the person authorize one private MCP run without confirming it in the web request", async () => {
    const authorized = {
      ...reviewChat,
      actions: [{ ...reviewChat.actions[0], mcp_authorized: true }],
    };
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: proposedSchedule },
      "/api/system/runner/chat/show": reviewChat,
      "/api/system/runner/chat/authorize-for-mcp": authorized,
    });
    renderAt(`/heinzel?chat=${sessionId}&approval-chat=${reviewChat.id}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    fireEvent.click(await panel.findByRole("button", { name: "Authorize MCP to run once" }));
    expect(await panel.findByText("Authorized for one MCP run; expires in five minutes")).toBeInTheDocument();
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/chat/authorize-for-mcp"))).toBe(true);
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/chat/confirm"))).toBe(false);
  });

  it("shows the daemon restart requirement when an old installed version blocks check-in approval", async () => {
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: proposedSchedule },
      "/api/system/runner/chat/show": reviewChat,
      "/api/system/runner/chat/authorize-for-mcp": {
        status: 400,
        body: {
          error:
            "Check-ins are blocked because the background service version is 0.7.27 and the last daemon service tick version is 0.7.27; run `hz system daemon restart`, wait for a service-managed tick from the current Heinzel, then review this action again",
        },
      },
    });
    renderAt(`/heinzel?chat=${sessionId}&approval-chat=${reviewChat.id}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    fireEvent.click(await panel.findByRole("button", { name: "Authorize MCP to run once" }));
    expect(await panel.findByText(/hz system daemon restart/)).toBeInTheDocument();
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/chat/confirm"))).toBe(false);
  });

  it("checks an interrupted confirmation without rerunning it and keeps an unknown result visible", async () => {
    const interrupted = {
      ...reviewChat,
      actions: [{ ...reviewChat.actions[0], status: "running" }],
    };
    const unresolved = {
      ...interrupted,
      actions: [
        {
          ...interrupted.actions[0],
          status: "uncertain",
          result: "This confirmation stopped before its result was saved. The action was not repeated.",
        },
      ],
    };
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: proposedSchedule },
      "/api/system/runner/chat/show": interrupted,
      "/api/system/runner/chat/recover": unresolved,
    });
    renderAt(`/heinzel?chat=${sessionId}&approval-chat=${reviewChat.id}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    fireEvent.click(await panel.findByRole("button", { name: "Check outcome without rerunning" }));
    expect(
      await panel.findByText("This confirmation stopped before its result was saved. The action was not repeated."),
    ).toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Do it" })).not.toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Review activation in chat" })).not.toBeInTheDocument();
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/chat/confirm"))).toBe(false);
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/chat/recover"))).toBe(true);
    fireEvent.click(panel.getByRole("button", { name: "I checked the schedule; close this recovery note" }));
    expect(await panel.findByRole("button", { name: "Review activation in chat" })).toBeInTheDocument();
  });

  it("retains recovery access when the confirmation acknowledgement is lost while the action is running", async () => {
    let showCount = 0;
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: proposedSchedule },
      "/api/system/runner/chat/show": () => {
        showCount += 1;
        return showCount === 1
          ? reviewChat
          : { ...reviewChat, actions: [{ ...reviewChat.actions[0], status: "running" }] };
      },
      "/api/system/runner/chat/confirm": { status: 503, body: { detail: "acknowledgement lost" } },
    });
    renderAt(`/heinzel?chat=${sessionId}&approval-chat=${reviewChat.id}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    fireEvent.click(await panel.findByRole("button", { name: "Do it" }));
    expect(await panel.findByRole("button", { name: "Check outcome without rerunning" })).toBeInTheDocument();
    expect(calls.filter((request) => new URL(request.url).pathname.endsWith("/chat/confirm"))).toHaveLength(1);
    expect(calls.some((request) => new URL(request.url).pathname.endsWith("/chat/recover"))).toBe(false);
  });

  it("does not leave a completed confirmation in the pending review flow after reload", async () => {
    mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: { ...proposedSchedule, status: "active" } },
      "/api/system/runner/chat/show": approvedChat,
    });
    renderAt(`/heinzel?chat=${sessionId}&approval-chat=${reviewChat.id}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await panel.findByText("active")).toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Do it" })).not.toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Check outcome without rerunning" })).not.toBeInTheDocument();
  });

  it("explains when an active schedule is dormant because the daemon is not installed", async () => {
    mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: { ...proposedSchedule, status: "active" } },
      "/api/system/daemon/status": {
        executable: null,
        failing: [],
        installed: false,
        installed_version: null,
        interval_minutes: null,
        jobs: 0,
        last_tick: null,
        loaded: false,
        paused: false,
        platform: "darwin",
        version: null,
        version_mismatch: false,
      },
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(
      await panel.findByText(/the background service is not installed, so check-ins are dormant/i),
    ).toBeInTheDocument();
    expect(panel.getByRole("link", { name: "Open background service settings" })).toHaveAttribute(
      "href",
      "/?settings=daemon",
    );
    expect(panel.queryByRole("button", { name: "Install" })).not.toBeInTheDocument();
  });

  it.each([
    ["paused", { paused: true }, /background service is paused, so check-ins are dormant/i],
    ["version mismatch", { version_mismatch: true }, /not verified running the installed Heinzel version/i],
    [
      "version mismatch with unknown cadence",
      { version_mismatch: true, interval_minutes: null },
      /not verified running the installed Heinzel version/i,
    ],
    ["slow cadence", { interval_minutes: 10 }, /cadence is unknown or slower than five minutes/i],
    ["unknown cadence", { interval_minutes: null }, /cadence is unknown or slower than five minutes/i],
    ["stale tick", { last_tick: "2000-01-01T00:00:00Z" }, /has not reported a recent valid tick/i],
    ["missing heartbeat", { last_tick: null }, /has not reported a recent valid tick/i],
    ["invalid heartbeat", { last_tick: "not-a-timestamp" }, /has not reported a recent valid tick/i],
    [
      "future heartbeat",
      { last_tick: new Date(Date.now() + 5 * 60_000).toISOString() },
      /has not reported a recent valid tick/i,
    ],
  ])("directs an active check-in to daemon recovery when readiness is %s", async (_case, change, copy) => {
    mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: { ...proposedSchedule, status: "active" } },
      "/api/system/daemon/status": {
        executable: "/usr/local/bin/hz",
        failing: [],
        installed: true,
        installed_version: "1.2.3",
        interval_minutes: 5,
        jobs: 1,
        last_tick: new Date().toISOString(),
        loaded: true,
        paused: false,
        platform: "darwin",
        version: "1.2.3",
        version_mismatch: false,
        ...change,
      },
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await panel.findByText(copy)).toBeInTheDocument();
    expect(panel.getByRole("link", { name: "Open background service settings" })).toHaveAttribute(
      "href",
      "/?settings=daemon",
    );
  });

  it("tolerates a small future heartbeat skew without claiming a daemon failure", async () => {
    mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: { ...proposedSchedule, status: "active" } },
      "/api/system/daemon/status": {
        executable: "/usr/local/bin/hz",
        failing: [],
        installed: true,
        installed_version: "1.2.3",
        interval_minutes: 5,
        jobs: 1,
        last_tick: new Date(Date.now() + 30_000).toISOString(),
        loaded: true,
        paused: false,
        platform: "darwin",
        version: "1.2.3",
        version_mismatch: false,
      },
    });
    renderAt(`/heinzel?chat=${sessionId}`);
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await panel.findByText("active")).toBeInTheDocument();
    expect(panel.queryByRole("link", { name: "Open background service settings" })).not.toBeInTheDocument();
  });

  it("rechecks readiness as an unchanged daemon heartbeat ages across status polls", async () => {
    let now = Date.parse("2026-10-29T12:00:00Z");
    vi.spyOn(Date, "now").mockImplementation(() => now);
    const observedAt = new Date(now).toISOString();
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/session": { ...snapshot, schedule: { ...proposedSchedule, status: "active" } },
      "/api/system/daemon/status": {
        executable: "/usr/local/bin/hz",
        failing: [],
        installed: true,
        installed_version: "1.2.3",
        interval_minutes: 1,
        jobs: 1,
        last_tick: observedAt,
        loaded: true,
        paused: false,
        platform: "darwin",
        version: "1.2.3",
        version_mismatch: false,
      },
    });
    sessionStorage.setItem("hz.token", "test-token");
    const client = queryClient();
    const router = createMemoryRouter(
      [{ path: "/heinzel", element: <DurableSession sessionId={sessionId} onClose={() => {}} /> }],
      { initialEntries: ["/heinzel"] },
    );
    const view = render(
      <Providers client={client}>
        <RouterProvider router={router} />
      </Providers>,
    );
    try {
      const schedule = within(await screen.findByRole("region", { name: "Five-minute check-in" }));
      expect(await schedule.findByText("active")).toBeInTheDocument();
      await act(async () => {
        await client.refetchQueries({ queryKey: daemonStatusKey });
      });
      expect(schedule.queryByRole("link", { name: "Open background service settings" })).not.toBeInTheDocument();
      now += 11 * 60_000;
      await act(async () => {
        await client.refetchQueries({ queryKey: daemonStatusKey });
      });
      expect(await schedule.findByText(/has not reported a recent valid tick/i)).toBeInTheDocument();
      expect(
        calls.filter((request) => new URL(request.url).pathname.endsWith("/daemon/status")).length,
      ).toBeGreaterThan(1);
    } finally {
      view.unmount();
      vi.restoreAllMocks();
    }
  });
});

it("shows recorded activity and stored drafts without exposing tool bodies or inventing approval", async () => {
  mockApi({
    ...shell,
    "/api/heinzel/session": {
      ...snapshot,
      appearance: { age: "grown", build: "regular", hat: "red", shirt: "blue", accessories: ["scarf"] },
      profile_revision: 1,
      messages: [{ id: "tool1", seq: 1, role: "tool", text: "private tool payload", status: "failed" }],
      pending_actions: [
        { id: "p1", status: "pending", preview: { title: "Review draft", target: "Report", after: "A draft" } },
      ],
      schedule: null,
    },
  });
  renderAt(`/heinzel/${sessionId}?chat=${sessionId}`);
  expect((await screen.findByText("Tool activity")).closest("[data-message-speaker]")).toHaveTextContent("Failed");
  expect(screen.queryByText("private tool payload")).not.toBeInTheDocument();
  expect(screen.getByText("Waiting for approval", { exact: false })).toBeInTheDocument();
  expect(screen.getByText("Draft: A draft")).toBeInTheDocument();
  expect(screen.getByText("Approval for this durable action is not available here yet.")).toBeInTheDocument();
  // The look is edited on the Heinzel's page, at its picture.
  fireEvent.click(await screen.findByRole("button", { name: /^Change .+ look$/ }));
  fireEvent.click(await screen.findByRole("radio", { name: /^Extras/ }));
  expect(screen.getByRole("checkbox", { name: "Scarf" })).toBeChecked();
});

it("shows the Heinzel's chosen look in the header and before its replies, not before the person's messages", async () => {
  mockApi({
    ...shell,
    "/api/heinzel/session": {
      ...snapshot,
      appearance: { age: "old", build: "round", beard: "long", hat: "blue", shirt: "purple", accessories: ["scarf"] },
      profile_revision: 1,
      messages: [
        { id: "u1", seq: 1, role: "user", text: "Hello", status: "completed" },
        { id: "a1", seq: 2, role: "assistant", text: "Good day", status: "completed" },
      ],
    },
  });
  const { container } = renderAt(`/?chat=${sessionId}`);
  // The face in the header is a press of its own, which leads to what can be changed.
  const face = await screen.findByRole("button", { name: "Customize Personal helper" });
  const header = face.querySelector('svg[data-view="bust"]') as SVGElement;
  expect(header).not.toBeNull();
  expect(header.querySelector('[fill="#1E88E5"]')).not.toBeNull();
  expect(header.querySelector('[fill="#8E5BD8"]')).not.toBeNull();
  const reply = (await screen.findByText("Good day")).closest("[data-message-speaker]") as HTMLElement;
  expect(reply).toHaveAttribute("data-message-speaker", "heinzel");
  expect(reply.querySelector('svg[data-view="bust"] [fill="#1E88E5"]')).not.toBeNull();
  expect(reply).toHaveTextContent("Personal helper");
  expect(reply).not.toHaveTextContent("assistant");
  const own = screen.getByText("Hello").closest("[data-message-speaker]") as HTMLElement;
  expect(own).toHaveAttribute("data-message-speaker", "you");
  expect(own.querySelector("svg[data-view]")).toBeNull(); // no face; the sign on the button below them is none
  await expectAccessible(container);
});

it("reads as a chat: formatted replies, the sent message at once, and the Heinzel thinking until it answers", async () => {
  let answer: ((value: unknown) => void) | null = null;
  let stored: Record<string, unknown> = { ...snapshot, name: "Bruno", profile_revision: 1, messages: [] };
  mockApi({
    ...shell,
    "/api/heinzel/session": () => stored,
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.json();
      return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 1 };
    },
    "/api/heinzel/answer-chat": async (request: Request) => {
      const body = await request.json();
      await new Promise((resolve) => {
        answer = resolve;
      });
      const reply = {
        id: "a1",
        seq: 2,
        role: "assistant",
        text: "Here is **the plan**:\n\n- one",
        status: "completed",
      };
      stored = {
        ...stored,
        messages: [{ id: body.request_id, seq: 1, role: "user", text: "What now?", status: "completed" }, reply],
      };
      return { session_id: sessionId, request_id: body.request_id, message: reply };
    },
  });
  renderAt(`/?chat=${sessionId}`);
  // An empty conversation greets with the figure instead of a blank pane.
  expect(await screen.findByText("What can I do for you?")).toBeInTheDocument();
  const composer = screen.getByLabelText(/^Message /);
  fireEvent.change(composer, { target: { value: "What now?" } });
  // Shift+Enter is a new line; Enter sends, as in every chat of the app.
  fireEvent.keyDown(composer, { key: "Enter", shiftKey: true });
  expect(screen.queryByText("Bruno is working on it")).not.toBeInTheDocument();
  fireEvent.keyDown(composer, { key: "Enter" });
  // One state at a time: hz has the message, so "Sending…" is over and the line says what it does.
  expect(await screen.findByText("Bruno is working on it")).toHaveAttribute("role", "status");
  expect(screen.getByText("thinks …")).toBeInTheDocument();
  expect(screen.queryByText("Sending…")).not.toBeInTheDocument();
  const sent = screen.getByText("What now?").closest("[data-message-speaker]") as HTMLElement;
  expect(sent).toHaveAttribute("data-message-speaker", "you");
  expect(sent).toHaveTextContent("What now?");
  expect(screen.queryByText("What can I do for you?")).not.toBeInTheDocument();
  await waitFor(() => expect(answer).not.toBeNull());
  await act(async () => answer?.(null));
  const reply = (await screen.findByText("the plan")).closest("[data-message-speaker]") as HTMLElement;
  expect(reply).toHaveAttribute("data-message-speaker", "heinzel");
  expect(screen.getByText("the plan").tagName).toBe("STRONG");
  expect(within(reply).getByRole("listitem")).toHaveTextContent("one");
  expect(reply).not.toHaveTextContent("**");
  await waitFor(() => expect(screen.queryByText("Bruno is working on it")).not.toBeInTheDocument());
  expect(screen.queryByText("Sending…")).not.toBeInTheDocument();
  expect(screen.getAllByText("What now?")).toHaveLength(1);
});

it("shows the reply as the Heinzel writes it, then only the final message from the journal", async () => {
  const releases: Array<() => void> = [];
  const next = () => new Promise<void>((resolve) => releases.push(resolve));
  let stored: Record<string, unknown> = { ...snapshot, name: "Bruno", profile_revision: 1, messages: [] };
  const reply = {
    id: "a1",
    seq: 2,
    role: "assistant",
    text: "Hello from the model, word by word",
    status: "completed",
  };
  const { calls } = mockApi({
    ...shell,
    "/api/heinzel/session": () => stored,
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.json();
      return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 1 };
    },
    "/api/stream/heinzel/answer-chat": async (request: Request) => {
      const body = await request.json();
      const encoder = new TextEncoder();
      const stream = new ReadableStream<Uint8Array>({
        async start(controller) {
          controller.enqueue(
            encoder.encode(
              frame("diagnostics", {
                preparation_ms: 12,
                discovery_ms: 3,
                provider_ms: 40,
                requests: 1,
                context: { messages: 2, input_tokens: null, window_tokens: null },
                servers: [
                  {
                    name: "Internal",
                    internal: true,
                    offered: true,
                    tool_count: 1,
                    tools: [{ name: "doctor", description: "Health" }],
                  },
                ],
              }) +
                frame("text", { text: "Hello " }) +
                frame("text", { text: "from" }),
            ),
          );
          await next();
          controller.enqueue(encoder.encode(frame("text", { text: " the model, word" })));
          await next();
          stored = {
            ...stored,
            messages: [{ id: body.request_id, seq: 1, role: "user", text: "Hi", status: "completed" }, reply],
          };
          controller.enqueue(
            encoder.encode(
              frame("text", { text: "Hello from the model", replace: true }) +
                frame("result", { data: { session_id: sessionId, request_id: body.request_id, message: reply } }),
            ),
          );
          controller.close();
        },
      });
      return new Response(stream, { headers: { "Content-Type": "text/event-stream" } });
    },
  });
  renderAt(`/?chat=${sessionId}`);
  const composer = await screen.findByLabelText(/^Message /);
  fireEvent.change(composer, { target: { value: "Hi" } });
  fireEvent.keyDown(composer, { key: "Enter" });
  // The partial reply grows in a Heinzel bubble above the line; it is busy, not a live region.
  const partial = (await screen.findByText("Hello from")).closest("[data-streaming]") as HTMLElement;
  await lookInside("Done", "For programmers");
  expect(await screen.findByText("Preparation: 12 ms")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /Internal/ }));
  expect(screen.getByText("doctor")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Back to chat diagnostics" }));
  await userEvent.click(screen.getByRole("button", { name: "Look inside" }));
  expect(screen.queryByRole("region", { name: "Chat diagnostics" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Look inside" })).toHaveFocus();
  expect(partial).toHaveAttribute("data-message-speaker", "heinzel");
  expect(partial).toHaveAttribute("aria-busy", "true");
  expect(partial.closest("[aria-live]")).toBeNull();
  expect(screen.getByText("writes the answer")).toBeInTheDocument();
  expect(screen.queryByText("Sending…")).not.toBeInTheDocument();
  const sent = calls.find((call) => new URL(call.url).pathname === "/api/stream/heinzel/answer-chat");
  expect(sent?.method).toBe("POST");
  // It grows in place with the next piece, still before any final message.
  await waitFor(() => expect(releases).toHaveLength(1));
  await act(async () => releases[0]?.());
  expect(await screen.findByText("Hello from the model, word")).toBe(within(partial).getByText(/^Hello from/));
  expect(screen.queryByText("Hello from the model, word by word")).not.toBeInTheDocument();
  await waitFor(() => expect(releases).toHaveLength(2));
  await act(async () => releases[1]?.());
  // The journal's final message replaces the partial one, once.
  await screen.findByText("Hello from the model, word by word");
  await waitFor(() => expect(document.querySelector("[data-streaming]")).toBeNull());
  expect(screen.queryByText("Sending…")).not.toBeInTheDocument();
  expect(screen.getAllByText(/Hello from the model/)).toHaveLength(1);
});

it("takes an answer hz refused off the screen while the next one is written", async () => {
  const releases: (() => void)[] = [];
  const held = () => new Promise<void>((release) => releases.push(release));
  mockApi({
    ...shell,
    "/api/heinzel/session": { ...snapshot, name: "Bruno", profile_revision: 1, messages: [] },
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.json();
      return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 1 };
    },
    "/api/stream/heinzel/answer-chat": () => {
      const encoder = new TextEncoder();
      const stream = new ReadableStream({
        async start(controller) {
          controller.enqueue(encoder.encode(frame("text", { text: "A first try" })));
          await held();
          controller.enqueue(encoder.encode(frame("text", { text: "", replace: true })));
          await held();
          controller.enqueue(encoder.encode(frame("text", { text: "The second" })));
          await held();
          controller.close();
        },
      });
      return new Response(stream, { headers: { "Content-Type": "text/event-stream" } });
    },
  });
  renderAt(`/?chat=${sessionId}`);
  const composer = await screen.findByLabelText(/^Message /);
  fireEvent.change(composer, { target: { value: "Hi" } });
  fireEvent.keyDown(composer, { key: "Enter" });
  await screen.findByText("A first try");
  await waitFor(() => expect(releases).toHaveLength(1));
  await act(async () => releases[0]?.());
  await waitFor(() => expect(document.querySelector("[data-streaming]")).toBeNull());
  expect(screen.queryByText("A first try")).not.toBeInTheDocument();
  await waitFor(() => expect(releases).toHaveLength(2));
  await act(async () => releases[1]?.());
  expect(await screen.findByText("The second")).toBeInTheDocument();
  await waitFor(() => expect(releases).toHaveLength(3));
  await act(async () => releases[2]?.());
});

it("falls back to the journal's whole answer when the stream breaks mid-reply", async () => {
  let stored: Record<string, unknown> = { ...snapshot, name: "Bruno", profile_revision: 1, messages: [] };
  mockApi({
    ...shell,
    "/api/heinzel/session": () => stored,
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.json();
      return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 1 };
    },
    "/api/stream/heinzel/answer-chat": async (request: Request) => {
      const body = await request.json();
      // The connection drops after a piece; the turn still finished and its message is in the journal.
      stored = {
        ...stored,
        messages: [
          { id: body.request_id, seq: 1, role: "user", text: "Hi", status: "completed" },
          { id: "a1", seq: 2, role: "assistant", text: "The whole answer", status: "completed" },
        ],
      };
      return new Response(frame("text", { text: "The wh" }), { headers: { "Content-Type": "text/event-stream" } });
    },
  });
  renderAt(`/?chat=${sessionId}`);
  const composer = await screen.findByLabelText(/^Message /);
  fireEvent.change(composer, { target: { value: "Hi" } });
  fireEvent.keyDown(composer, { key: "Enter" });
  expect(await screen.findByText("The whole answer")).toBeInTheDocument();
  await waitFor(() => expect(document.querySelector("[data-streaming]")).toBeNull());
  expect(screen.queryByText("The wh")).not.toBeInTheDocument();
});

it("grows a streamed reply by its deltas and starts over when the stream says so", () => {
  let text = "";
  for (const event of [
    { event: "text", data: { text: "Good " } },
    { event: "tool", data: { name: "search" } },
    { event: "text", data: { text: "day" } },
    { event: "text", data: { text: 3 } },
  ])
    text = grownReply(text, event);
  expect(text).toBe("Good day");
  expect(grownReply(text, { event: "text", data: { text: "Which day?", replace: true } })).toBe("Which day?");
});

it("tells message days and times on this device's clock, not in the calendar's zone", async () => {
  // 12:00 UTC is 02:00 the next day at UTC+14: a chat that took the calendar's zone would say "31 October".
  const at = "2026-10-30T12:00:00Z";
  mockApi({
    ...shell,
    "/api/org/agenda": { timezone: "Pacific/Kiritimati", current: null, next: null },
    "/api/heinzel/session": {
      ...snapshot,
      profile_revision: 1,
      messages: [{ id: "a1", seq: 2, role: "assistant", text: "Good day", status: "completed", at }],
    },
  });
  renderAt(`/?chat=${sessionId}`);
  await screen.findByText("Good day", { exact: false });
  const own = timeOfDay(at, ownZone());
  expect(own).not.toBe("02:00");
  await waitFor(() => expect(document.querySelector(`time.sr-only[datetime="${at}"]`)).toHaveTextContent(own));
  expect(document.querySelector("[data-day-heading]")).toHaveTextContent(dayHeading(at, new Date(), ownZone()));
});

it("keeps the conversation first: no Details block in the chat, and the button says Send", async () => {
  // The newest message sits 500 px below the bottom edge of the conversation's own scroll area.
  const pageScrolled = vi.fn();
  Element.prototype.scrollIntoView = pageScrolled;
  const rects = vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    return { bottom: this.hasAttribute("data-newest") ? 900 : 400 } as DOMRect;
  });
  mockApi({
    ...shell,
    "/api/heinzel/session": {
      ...snapshot,
      profile_revision: 1,
      messages: [{ id: "a1", seq: 2, role: "assistant", text: "Good day", status: "completed" }],
    },
  });
  renderAt(`/?chat=${sessionId}`);
  await screen.findByText("Good day", { exact: false });
  expect(screen.queryByText("Details", { exact: true })).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Proposed Heinzel terms" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Send" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Queue message" })).not.toBeInTheDocument();
  try {
    // Only the conversation scrolls to it: moving the page too would push a phone's composer off the screen.
    const list = screen.getByText("Good day").closest(".overflow-y-auto") as HTMLElement;
    await waitFor(() => expect(list.scrollTop).toBe(512));
    expect(pageScrolled).not.toHaveBeenCalled();
  } finally {
    rects.mockRestore();
    delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
  }
});

it("names the cause of a failed turn in its line, with the way to the AI settings beside it", async () => {
  mockApi({
    ...shell,
    "/api/heinzel/session": { ...snapshot, profile_revision: 1 },
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.json();
      return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 1 };
    },
    "/api/heinzel/answer-chat": {
      status: 400,
      body: { error: "The subscription response could not be safely admitted or verified" },
    },
    "/api/heinzel/chat-turn-state": async (request: Request) => ({
      session_id: sessionId,
      request_id: new URL(request.url).searchParams.get("request_id"),
      status: "unresolved",
    }),
  });
  renderAt(`/?chat=${sessionId}`);
  fireEvent.change(await screen.findByLabelText(/^Message /), { target: { value: "Hello there" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  const failure = (await screen.findByText(/safely admitted or verified/)).closest("[role=alert]") as HTMLElement;
  expect(failure).toHaveTextContent(
    "Not answered: The subscription response could not be safely admitted or verified.",
  );
  expect(within(failure).getByRole("link", { name: "Check AI access in Settings" })).toHaveAttribute(
    "href",
    expect.stringContaining("settings=ai"),
  );
  // No card, no form: the line is all there is to decide.
  expect(within(failure).getAllByRole("button")).toHaveLength(2);
  expect(document.querySelector("details")?.textContent ?? "").not.toMatch(/message/i);
});

it("shows only owner-session associations and recorded review states in the agent chat", async () => {
  const ref = "https://docs.google.com/document/d/abc123_DEF456/edit";
  const { calls } = mockApi({
    ...shell,
    "/api/heinzel/session": {
      ...snapshot,
      pending_actions: [
        {
          id: "draft-1",
          operation: "publish",
          status: "pending",
          preview: { title: "Weekly notes", after: "Proposed draft" },
        },
        { id: "draft-2", operation: "send", status: "uncertain" },
      ],
      contracts: [{ id: "contract-1", version: 1, title: "Check-in", status: "approved" }],
    },
    "/api/heinzel/personal-artifacts": {
      session_id: sessionId,
      artifacts: [
        {
          session_id: sessionId,
          request_id: "file-1",
          provider: "google",
          kind: "document",
          ref,
          provenance: "principal-submitted",
        },
      ],
    },
  });
  renderAt(`/heinzel/${sessionId}?chat=${sessionId}`);
  await openRecords();
  const link = await screen.findByRole("link", { name: /Google Doc/ });
  expect(link).toHaveAttribute("href", ref);
  expect(screen.getAllByText(/hz has not checked your access/).length).toBeGreaterThan(0);
  expect(screen.getByText("Weekly notes")).toBeInTheDocument();
  expect(screen.getByText("Status: Waiting for approval")).toBeInTheDocument();
  expect(screen.getByText("Draft: Proposed draft")).toBeInTheDocument();
  expect(screen.getByText("Status: uncertain")).toBeInTheDocument();
  expect(screen.getByText(/Contract v1: approved/)).toBeInTheDocument();
  const request = calls.find((call) => new URL(call.url).pathname.endsWith("/personal-artifacts"));
  expect(new URL(request?.url ?? "").searchParams.get("session_id")).toBe(sessionId);
});

it("does not display another session's action or request its associations", async () => {
  const other = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
  const { calls } = mockApi({
    ...shell,
    "/api/heinzel/session": {
      ...snapshot,
      session_id: other,
      pending_actions: [{ id: "foreign", operation: "private-action", status: "pending" }],
    },
  });
  renderAt(`/?chat=${sessionId}`);
  expect(await screen.findByText("This personal conversation could not be loaded.")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Personal helper" })).not.toBeInTheDocument();
  expect(screen.queryByText(/private-action/)).not.toBeInTheDocument();
  expect(calls.some((call) => new URL(call.url).pathname.endsWith("/personal-artifacts"))).toBe(false);
});

it("holds source review while the reply is unsettled", async () => {
  let finishAnswer: (() => void) | undefined;
  let answerStarted = false;
  let displayed = { ...snapshot, messages: [...snapshot.messages] };
  const { calls } = mockApi({
    ...shell,
    "/api/system/config/show": {
      ...config,
      settings: [
        ...config.settings,
        {
          section: "hz",
          key: "features",
          value: [],
          description: "",
          env: "HZ_FEATURES",
        },
      ],
    },
    "/api/heinzel/session": () => displayed,
    "/api/heinzel/connected-read-options": () => [
      { capability: "calendar", method: "events", provider: "fixture", source: "fixture", input_schema: {} },
    ],
    "/api/heinzel/connected-read-state": () => ({
      session_id: sessionId,
      status: "none",
      proposal: null,
      descriptor: null,
    }),
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.json();
      return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 2 };
    },
    "/api/heinzel/answer-chat": async (request: Request) => {
      const body = await request.json();
      answerStarted = true;
      await new Promise<void>((resolve) => {
        finishAnswer = resolve;
      });
      return {
        session_id: sessionId,
        request_id: body.request_id,
        message: { id: "answer", seq: 2, role: "assistant" },
      };
    },
  });
  sessionStorage.setItem("hz.token", "test-token");
  const client = queryClient();
  // The source review sits on the Heinzel's page, beside its chat: the page holds it while the chat's reply is open.
  const router = createMemoryRouter(
    [
      {
        element: <InsideAround chatSeen />,
        children: [
          {
            path: "/heinzel/:id",
            element: (
              <>
                <HeinzelPage />
                <DurableSession sessionId={sessionId} onClose={() => {}} />
              </>
            ),
          },
        ],
      },
    ],
    { initialEntries: [`/heinzel/${sessionId}?inside=done`] },
  );
  render(
    <Providers client={client}>
      <RouterProvider router={router} />
    </Providers>,
  );
  await openRecords();
  fireEvent.change(await screen.findByLabelText("Read operation"), { target: { value: "calendar.events" } });
  expect(screen.getByRole("button", { name: "Prepare review" })).toBeEnabled();
  const box = screen.getByLabelText(/^Message /);
  fireEvent.change(box, { target: { value: "Suggest an interval" } });
  fireEvent.click(within(box.closest("form") as HTMLElement).getByRole("button", { name: "Send" }));
  await waitFor(() => expect(answerStarted).toBe(true));
  displayed = {
    ...snapshot,
    messages: [
      ...snapshot.messages,
      { id: "answer", seq: 2, role: "assistant", text: "Read complete.", status: "pending" },
    ],
  };
  // Polling can expose the saved reply before the owning answer response and writer have settled.
  await act(async () => {
    client.setQueryData(["heinzel", "session", sessionId], displayed);
  });
  expect(await screen.findByText("Read complete.")).toBeInTheDocument();
  const prepare = screen.getByRole("button", { name: "Prepare review" });
  try {
    expect(prepare).toBeDisabled();
    fireEvent.click(prepare);
    expect(calls.filter((request) => new URL(request.url).pathname.includes("propose-connected-read"))).toHaveLength(0);
  } finally {
    await act(async () => {
      finishAnswer?.();
    });
  }
  await waitFor(() => expect(prepare).toBeEnabled());
});

const found = (session: string, place: number, text: string, places = [place]) => ({
  hits: [{ session_id: session, place, at: "2026-05-04T12:00:00Z", who: "person", run: "", text, marks: [] }],
  ...{ total: 1, places, looked: 9, gone: 0 },
});
const oldPlace = (request: Request) =>
  new URL(request.url).searchParams.get("place") === "154"
    ? { ...snapshot, place: 154, messages: [{ id: "old", seq: 154, role: "user", text: "Old matching message" }] }
    : { ...snapshot, earlier_cursor: "earlier" };

it("shows a search match beyond the loaded conversation page while one types", async () => {
  const { calls } = mockApi({
    ...shell,
    "/api/system/config/show": historySearchConfig(),
    "/api/heinzel/session": oldPlace,
    "/api/heinzel/chat-find": () => found(sessionId, 154, "Old matching message"),
  });
  renderAt(`/heinzel?chat=${sessionId}`);
  const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
  await panel.findByText("Hello");
  await searchThisChat();
  const search = within(panel.getByRole("search", { name: "Search Heinzel chats" }));
  const field = search.getByLabelText("Search messages");
  expect(field).toHaveFocus();
  // Where the keyboard stands in the very moment the message comes onto the page, before anything is left to run.
  let focusedWhenShown: Element | null | undefined;
  const shows = new MutationObserver(() => {
    if (focusedWhenShown === undefined && document.getElementById("message-154"))
      focusedWhenShown = document.activeElement;
  });
  shows.observe(document.body, { childList: true, subtree: true });
  fireEvent.change(field, { target: { value: "matching" } });
  await waitFor(() => expect(panel.getByText("Search result")).toBeInTheDocument());
  shows.disconnect();
  expect(focusedWhenShown).toBe(field);
  expect(panel.getByText("Search result").parentElement).toHaveTextContent("Old matching message");
  expect(search.getByRole("status")).toHaveTextContent("1 of 1");
  // The keyboard stays with the search, and goes to the message once it is closed.
  expect(field).toHaveFocus();
  fireEvent.keyDown(field, { key: "Escape" });
  expect(panel.queryByRole("search")).not.toBeInTheDocument();
  expect(panel.getByText("Old matching message").closest("#message-154")).toHaveFocus();
  const asked = await calls
    .find((request) => request.url.includes("chat-find"))
    ?.clone()
    .json();
  expect(asked.question).toMatchObject({ session_id: sessionId, words: "matching", who: null, files: false });
  expect(calls.some((request) => request.url.includes("matching"))).toBe(false);
  // It is an older place, and one press leads back to the end.
  expect(panel.getByText("You are reading older messages.")).toBeInTheDocument();
  expect(panel.queryByText("Hello")).not.toBeInTheDocument();
  fireEvent.click(panel.getByRole("button", { name: "Newest messages" }));
  expect(await panel.findByText("Hello")).toBeInTheDocument();
  expect(panel.queryByText("You are reading older messages.")).not.toBeInTheDocument();
});

it("gives the focus back after a search, and leaves it in the composer when the chat is read anew", async () => {
  const client = queryClient();
  mockApi({
    ...shell,
    "/api/system/config/show": historySearchConfig(),
    "/api/heinzel/session": oldPlace,
    "/api/heinzel/chat-find": () => found(sessionId, 154, "Old matching message"),
  });
  sessionStorage.setItem("hz.token", "test-token");
  const router = createMemoryRouter(routes, { initialEntries: [`/heinzel?chat=${sessionId}`] });
  render(
    <Providers client={client}>
      <RouterProvider router={router} />
    </Providers>,
  );
  const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
  await panel.findByText("Hello");
  const more = await searchThisChat();
  fireEvent.keyDown(panel.getByLabelText("Search messages"), { key: "Escape" });
  expect(panel.queryByRole("search")).not.toBeInTheDocument();
  expect(more).toHaveFocus();
  await searchThisChat();
  fireEvent.change(panel.getByLabelText("Search messages"), { target: { value: "matching" } });
  await waitFor(() => expect(document.getElementById("message-154")).toBeInTheDocument());
  // A refresh of the conversation does not take focus away from the composer.
  const composer = panel.getByLabelText(/^Message /);
  composer.focus();
  await act(async () => {
    await client.invalidateQueries({ queryKey: ["heinzel", "session"] });
  });
  expect(composer).toHaveFocus();
});

it("opens the search with Cmd+F in the chat, and leaves it to the browser elsewhere and the second time", async () => {
  mockApi({ ...shell, "/api/heinzel/session": () => snapshot });
  renderAt(`/heinzel?chat=${sessionId}`);
  const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
  await panel.findByText("Hello");
  const press = (node: Element) => !fireEvent.keyDown(node, { key: "f", metaKey: true });
  (document.activeElement as HTMLElement | null)?.blur();
  expect(press(document.body)).toBe(false);
  expect(panel.queryByRole("search")).not.toBeInTheDocument();
  const composer = panel.getByLabelText(/^Message /);
  composer.focus();
  expect(press(composer)).toBe(true);
  const field = panel.getByLabelText("Search messages");
  expect(field).toHaveFocus();
  expect(press(field)).toBe(false);
  fireEvent.keyDown(field, { key: "Escape" });
  expect(composer).toHaveFocus();
});

it("opens a match in another Heinzel's chat without confirming any action", async () => {
  const target = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
  const { calls } = mockApi({
    ...shell,
    "/api/system/config/show": historySearchConfig(),
    "/api/heinzel/session": (request: Request) => {
      const terms = new URL(request.url).searchParams;
      return terms.get("session_id") === target
        ? {
            ...snapshot,
            session_id: target,
            name: "Other helper",
            messages: [{ id: "other", seq: 9, role: "user", text: "Other private match" }],
          }
        : snapshot;
    },
    "/api/heinzel/chat-find": () => found(target, 9, "Other private match", []),
  });
  sessionStorage.setItem("hz.token", "test-token");
  const router = createMemoryRouter(routes, {
    initialEntries: [
      `/heinzel?chat=${sessionId}&contract-chat=old&schedule-chat=old&schedule-request=old&notification-chat=old&connected-chat=old`,
    ],
  });
  render(
    <Providers client={queryClient()}>
      <RouterProvider router={router} />
    </Providers>,
  );
  const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
  await panel.findByText("Hello");
  await searchThisChat();
  const search = within(panel.getByRole("search", { name: "Search Heinzel chats" }));
  fireEvent.click(search.getByRole("button", { name: "Who, when and where" }));
  fireEvent.click(search.getByRole("button", { name: "All Heinzels" }));
  fireEvent.change(search.getByLabelText("Search messages"), { target: { value: "match" } });
  fireEvent.click(await search.findByRole("button", { name: /Other private match/ }));
  await waitFor(() => expect(panel.getByText("Search result").parentElement).toHaveTextContent("Other private match"));
  // The old review links landed inside the first Heinzel; the jump takes the large view along to the one whose chat it
  // is now, and keeps no review link of the first.
  await waitFor(() => expect(router.state.location.pathname).toBe(`/heinzel/${target}`));
  expect([...new URLSearchParams(router.state.location.search)]).toEqual([["chat", target]]);
  await waitFor(() => expect(router.state.location.state).toBeNull());
  expect(calls.filter((request) => request.method === "POST").map((request) => new URL(request.url).pathname)).toEqual([
    "/api/heinzel/chat-find",
  ]);
});

// A search leads to a message by its number; a Heinzel's life by a cursor, whose page begins with that message.
it.each([
  ["place", { place: 154 }],
  ["cursor", { cursor: "c154" }],
])("opens the chat at the message a %s leads to, and marks it", async (kind, leads) => {
  const old = [
    { id: "old", seq: 154, role: "user", text: "Watered the plants" },
    { id: "reply", seq: 155, role: "assistant", text: "They needed it." },
  ];
  const { calls } = mockApi({
    ...shell,
    "/api/heinzel/session": (request: Request) => {
      const asked = new URL(request.url).searchParams;
      if (asked.get("place") === "154") return { ...snapshot, place: 154, messages: old };
      return asked.get("cursor") === "c154" ? { ...snapshot, messages: old } : snapshot;
    },
  });
  sessionStorage.setItem("hz.token", "test-token");
  const router = createMemoryRouter(routes, {
    initialEntries: [
      {
        pathname: "/heinzel",
        search: `?chat=${sessionId}`,
        state: { conversationJump: { sessionId, ...leads } },
      },
    ],
  });
  render(
    <Providers client={queryClient()}>
      <RouterProvider router={router} />
    </Providers>,
  );
  const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
  expect((await panel.findByText("Search result")).parentElement).toHaveTextContent("Watered the plants");
  expect(panel.getAllByText("Search result")).toHaveLength(1);
  expect(document.getElementById("message-154")).toHaveFocus();
  expect(calls.some((request) => new URL(request.url).searchParams.has(kind))).toBe(true);
  expect(router.state.location.state).toBeNull();
});

it("keeps search closed until the menu at the name asks for it and ignores cursor text in the browser URL", async () => {
  const { calls } = mockApi({ ...shell, "/api/heinzel/session": () => snapshot });
  renderAt(`/heinzel?chat=${sessionId}&history=unexpected-cursor`);
  const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
  await panel.findByText("Hello");
  expect(panel.queryByRole("search")).not.toBeInTheDocument();
  await searchThisChat();
  expect(await panel.findByRole("search", { name: "Search Heinzel chats" })).toBeInTheDocument();
  expect(
    calls.some((request) => {
      const url = new URL(request.url);
      return url.pathname.includes("chat-find") || url.searchParams.get("cursor") === "unexpected-cursor";
    }),
  ).toBe(false);
});

it.each(["contract-chat", "schedule-chat", "notification-chat", "connected-chat"])(
  "lands a %s review link on the Heinzel's page, with the chat beside it",
  async (key) => {
    mockApi({ ...shell, "/api/heinzel/session": snapshot });
    sessionStorage.setItem("hz.token", "test-token");
    const router = createMemoryRouter(routes, {
      initialEntries: [`/doctor?chat=${sessionId}&${key}=0123456789abcdef`],
    });
    render(
      <Providers client={queryClient()}>
        <RouterProvider router={router} />
      </Providers>,
    );
    await waitFor(() => expect(router.state.location.pathname).toBe(`/heinzel/${sessionId}`));
    expect(new URLSearchParams(router.state.location.search).get(key)).toBe("0123456789abcdef");
    expect(await screen.findByRole("heading", { name: "Inside Personal helper", level: 1 })).toBeInTheDocument();
    expect(within(screen.getByRole("complementary", { name: "Chat" })).getByLabelText(/^Message /)).toBeVisible();
  },
);

it("keeps a review decided in the chat itself in the chat", async () => {
  mockApi({ ...shell, "/api/heinzel/session": snapshot });
  sessionStorage.setItem("hz.token", "test-token");
  const router = createMemoryRouter(routes, {
    initialEntries: [`/doctor?chat=${sessionId}&agent-chat=0123456789abcdef`],
  });
  render(
    <Providers client={queryClient()}>
      <RouterProvider router={router} />
    </Providers>,
  );
  await screen.findByLabelText(/^Message /);
  expect(router.state.location.pathname).toBe("/doctor");
});

it("offers no composer for a retired Heinzel, only the press that brings it back", async () => {
  mockApi({ ...shell, "/api/heinzel/session": { ...snapshot, state: "retired" } });
  sessionStorage.setItem("hz.token", "test-token");
  const router = createMemoryRouter(routes, { initialEntries: [`/doctor?chat=${sessionId}`] });
  render(
    <Providers client={queryClient()}>
      <RouterProvider router={router} />
    </Providers>,
  );
  const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
  const words = "Personal helper is retired. Everything Personal helper did is still here.";
  expect(await chat.findByText(words)).toBeInTheDocument();
  expect(chat.queryByLabelText(/^Message /)).not.toBeInTheDocument();
  fireEvent.click(chat.getByRole("button", { name: "Bring Personal helper back" }));
  expect(await screen.findByRole("alertdialog", { name: "Bring Personal helper back?" })).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/doctor");
});

it.each([
  ["awake", 1],
  ["retired", 0],
])("asks for a yes to a changed instruction file below the answer of one that is %s", async (state, lines) => {
  const digest = "b".repeat(24);
  const file = { kind: "file", state: "waits", digest, path: "AGENTS.md", folder: "/shop", folder_name: "shop" };
  const answer = { id: "m2", seq: 2, role: "assistant", text: "It is done.", status: "completed", noticed: [digest] };
  const rows = [{ ...file, by: "heinzel", by_name: "Kuno", goes_on: true }];
  mockApi({
    ...shell,
    "/api/heinzel/session": { ...snapshot, state, messages: [answer] },
    "/api/heinzel/goes-by": { session_id: sessionId, turn_id: null, recorded: true, folders: 1, closed: [], rows },
  });
  sessionStorage.setItem("hz.token", "test-token");
  const router = createMemoryRouter(routes, { initialEntries: [`/doctor?chat=${sessionId}`] });
  const client = queryClient();
  render(
    <Providers client={client}>
      <RouterProvider router={router} />
    </Providers>,
  );
  expect(await screen.findByText("It is done.")).toBeInTheDocument();
  if (lines) expect(await screen.findByText(/^Kuno changed AGENTS\.md in shop\./)).toBeInTheDocument();
  await waitFor(() => expect(client.isFetching()).toBe(0));
  expect(screen.queryAllByRole("button", { name: "Yes, AGENTS.md counts" })).toHaveLength(lines);
});

it("discards previous authority diagnostics and ignores late stream measurements", async () => {
  let channel: ReadableStreamDefaultController<Uint8Array> | undefined;
  const encoder = new TextEncoder();
  const diagnostic = (preparation_ms: number) =>
    frame("diagnostics", {
      preparation_ms,
      discovery_ms: 0,
      provider_ms: 0,
      requests: 1,
      context: {},
      servers: [
        {
          name: "private-server",
          internal: false,
          offered: false,
          tool_count: null,
          tools: [],
          gateway_tool_count: 1,
          gateway_tools: [{ name: "private-tool", description: "Private discovered description" }],
        },
      ],
    });
  mockApi({
    ...shell,
    "/api/heinzel/session": () => ({ ...snapshot, messages: [] }),
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.json();
      return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 1 };
    },
    "/api/stream/heinzel/answer-chat": () =>
      new Response(
        new ReadableStream<Uint8Array>({
          start(controller) {
            channel = controller;
            controller.enqueue(encoder.encode(diagnostic(813)));
          },
        }),
        { headers: { "Content-Type": "text/event-stream" } },
      ),
  });
  renderAt(`/?chat=${sessionId}`);
  const composer = await screen.findByLabelText(/^Message /);
  fireEvent.change(composer, { target: { value: "Hi" } });
  fireEvent.keyDown(composer, { key: "Enter" });
  await waitFor(() => expect(channel).toBeDefined());
  await lookInside("Done", "For programmers");
  expect(await screen.findByText("Preparation: 813 ms")).toBeInTheDocument();
  expect(screen.getByText("private-server")).toBeInTheDocument();
  act(() => {
    sessionStorage.setItem("hz.token", "replacement-token");
    window.dispatchEvent(new Event("storage"));
  });
  expect(screen.queryByText("Preparation: 813 ms")).not.toBeInTheDocument();
  await act(async () => {
    channel?.enqueue(encoder.encode(diagnostic(913)));
    channel?.close();
  });
  expect(await screen.findByText(/Send a message to measure a turn/)).toBeInTheDocument();
  expect(screen.queryByText("Preparation: 913 ms")).not.toBeInTheDocument();
  expect(screen.queryByText("private-server")).not.toBeInTheDocument();
  expect(screen.queryByText("Private discovered description")).not.toBeInTheDocument();
});
