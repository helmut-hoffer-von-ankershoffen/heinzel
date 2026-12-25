import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { expectAccessible, mockApi } from "@/test/render";
import { MenuBarSurface, menuBarSurface } from "./MenuBarCalendar";
import { QuickEntry } from "./QuickEntry";
import { defaultRecipient, keyAction, type SendOutcome, sendQuickEntry, settle } from "./quickEntryModel";

const at = "2026-11-28T09:00:00Z";
const ada = { session_id: "hz-ada", name: "Ada", state: "awake", last_approved_at: "2026-11-27T10:00:00Z" };
const bo = { session_id: "hz-bo", name: "Bo", state: "asleep", last_approved_at: "2026-11-28T08:00:00Z" };
const cy = { session_id: "hz-cy", name: "Cy", state: "retired", last_approved_at: "2026-11-28T09:00:00Z" };
const listing = (items: object[]) => ({
  sessions: items.map((item) => ({ last_seq: 1, updated_at: at, waiting_count: 0, ...item })),
});

afterEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  vi.restoreAllMocks();
});

describe("quick entry rules (shared with the Mac app)", () => {
  it("defaults to the remembered Heinzel, else the most recently approved, else the first", () => {
    expect(defaultRecipient([ada, bo, cy], "hz-ada")).toBe("hz-ada");
    expect(defaultRecipient([ada, bo, cy], null)).toBe("hz-bo");
    expect(defaultRecipient([ada, bo, cy], "hz-cy")).toBe("hz-bo");
    expect(defaultRecipient([ada, bo], "hz-gone")).toBe("hz-bo");
    expect(
      defaultRecipient(
        [
          { ...ada, last_approved_at: at },
          { ...bo, last_approved_at: at },
        ],
        null,
      ),
    ).toBe("hz-ada");
    expect(defaultRecipient([{ ...ada, last_approved_at: null }, bo], null)).toBe("hz-bo");
    expect(defaultRecipient([{ ...ada, last_approved_at: null }], null)).toBe("hz-ada");
    expect(defaultRecipient([cy], null)).toBeNull();
  });

  it("maps Return, Shift-Return and Escape", () => {
    const key = (key: string, extra = {}) =>
      keyAction({ key, shiftKey: false, altKey: false, metaKey: false, ctrlKey: false, ...extra });
    expect(key("Enter")).toBe("send");
    expect(key("Enter", { shiftKey: true })).toBe("newline");
    expect(key("Enter", { metaKey: true })).toBe("ignore");
    expect(key("Enter", { isComposing: true })).toBe("ignore");
    expect(key("Escape")).toBe("close");
    expect(key("a")).toBe("ignore");
  });

  it("settles to Sent once the inbox has it, even if the reply is not confirmed", () => {
    expect(settle("replied", true)).toEqual({ kind: "replied" });
    expect(settle("unconfirmed", true)).toEqual({ kind: "sent" });
    expect(settle("sign-in", false)).toMatchObject({ kind: "failed", message: expect.stringMatching(/Sign in/) });
    expect(settle("rejected", false)).toMatchObject({ kind: "failed" });
  });

  it("writes the inbox, reports it, then waits for the reply with the same request id", async () => {
    sessionStorage.setItem("hz.token", "t".repeat(40));
    const calls: [string, unknown][] = [];
    const answers: Record<string, Response> = {
      "/api/heinzel/chat": Response.json({
        session_id: "hz-ada",
        request_id: "r1",
        disposition: "queued",
        inbox_position: 1,
      }),
      "/api/heinzel/answer-chat": Response.json({
        session_id: "hz-ada",
        request_id: "r1",
        message: { role: "assistant" },
      }),
    };
    const fetchImpl = vi.fn(async (path: string, body: unknown) => {
      calls.push([path, body]);
      return answers[path] as Response;
    });
    const delivered = vi.fn();
    const outcome = await sendQuickEntry({
      sessionId: "hz-ada",
      requestId: "r1",
      text: "Hello",
      onDelivered: delivered,
      fetchImpl,
    });
    expect(outcome).toBe("replied");
    expect(delivered).toHaveBeenCalledOnce();
    expect(calls).toEqual([
      ["/api/heinzel/chat", { session_id: "hz-ada", request_id: "r1", message: "Hello", when_busy: "follow_up" }],
      ["/api/heinzel/answer-chat", { session_id: "hz-ada", request_id: "r1" }],
    ]);
  });

  it("asks how the answer stands when it takes longer than the entry waits", async () => {
    sessionStorage.setItem("hz.token", "t".repeat(40));
    const run = (state: Response | Error) =>
      sendQuickEntry({
        sessionId: "hz-ada",
        requestId: "r1",
        text: "Hello",
        onDelivered: () => {},
        fetchImpl: async (path) => {
          if (path.endsWith("/answer-chat")) throw new DOMException("The wait is over", "TimeoutError");
          return Response.json({ session_id: "hz-ada", request_id: "r1", disposition: "started", inbox_position: 1 });
        },
        lookImpl: async (path, query) => {
          expect([path, query]).toEqual(["/api/heinzel/chat-turn-state", { session_id: "hz-ada", request_id: "r1" }]);
          if (state instanceof Error) throw state;
          return state;
        },
      });
    const state = (status: string, running: boolean, request_id = "r1") =>
      Response.json({ request_id, status, running });
    expect(await run(state("unresolved", true))).toBe("working");
    expect(await run(state("completed", false))).toBe("replied");
    expect(await run(state("unresolved", false))).toBe("unconfirmed");
    expect(await run(state("unresolved", true, "other"))).toBe("unconfirmed");
    expect(await run(new Response(null, { status: 503 }))).toBe("unconfirmed");
    expect(await run(new Error("offline"))).toBe("unconfirmed");
  });

  it("never reports delivery for a refused or unreadable inbox answer", async () => {
    sessionStorage.setItem("hz.token", "t".repeat(40));
    const run = (response: Response) =>
      sendQuickEntry({
        sessionId: "hz-ada",
        requestId: "r1",
        text: "Hello",
        onDelivered: () => {
          throw new Error("must not deliver");
        },
        fetchImpl: async () => response,
      });
    expect(await run(new Response(null, { status: 401 }))).toBe("sign-in");
    expect(await run(new Response(null, { status: 422 }))).toBe("rejected");
    expect(await run(new Response(null, { status: 500 }))).toBe("unconfirmed");
    expect(await run(Response.json({ session_id: "hz-ada", request_id: "other" }))).toBe("unconfirmed");
    sessionStorage.clear();
    expect(await run(new Response(null, { status: 200 }))).toBe("sign-in");
  });
});

function renderEntry(send: Parameters<typeof QuickEntry>[0]["send"], handlers = { open: vi.fn(), close: vi.fn() }) {
  render(
    <Providers client={queryClient()}>
      <QuickEntry onOpenChat={handlers.open} onClose={handlers.close} send={send} />
    </Providers>,
  );
  return handlers;
}

describe("QuickEntry", () => {
  it("defaults to the most recently approved Heinzel and lets you pick another", async () => {
    mockApi({ "/api/heinzel/sessions": listing([ada, bo, cy]) });
    renderEntry(vi.fn());
    const picker = await screen.findByRole("combobox", { name: "Send to" });
    await waitFor(() => expect(picker).toHaveValue("hz-bo"));
    expect(within(picker).queryByRole("option", { name: "Cy" })).toBeNull();
    await userEvent.selectOptions(picker, "hz-ada");
    expect(picker).toHaveValue("hz-ada");
  });

  it("sends on Return, adds a line on Shift-Return, shows Sent then the reply, and opens the chat", async () => {
    mockApi({ "/api/heinzel/sessions": listing([ada, bo]) });
    let finish: (outcome: SendOutcome) => void = () => {};
    const send = vi.fn(
      ({ onDelivered }: { onDelivered: () => void }) =>
        new Promise<SendOutcome>((resolve) => {
          onDelivered();
          finish = resolve;
        }),
    );
    const handlers = renderEntry(send as never);
    const user = userEvent.setup();
    const field = await screen.findByRole("textbox", { name: "Message to a Heinzel" });
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Send to" })).toHaveValue("hz-bo"));
    expect(field).toHaveFocus();
    expect(field).toHaveAttribute("placeholder", "What can I help you with?");
    await user.type(field, "First line{Shift>}{Enter}{/Shift}second line");
    expect(field).toHaveValue("First line\nsecond line");
    expect(send).not.toHaveBeenCalled();
    await user.type(field, "{Enter}");
    expect(send).toHaveBeenCalledWith(
      expect.objectContaining({ sessionId: "hz-bo", text: "First line\nsecond line", requestId: expect.any(String) }),
    );
    expect(await screen.findByRole("status")).toHaveTextContent("Sent to Bo.");
    expect(localStorage.getItem("hz.quickEntry.recent")).toBe("hz-bo");
    await act(async () => finish("replied"));
    expect(screen.getByRole("status")).toHaveTextContent("Sent. Bo replied.");
    await user.click(screen.getByRole("button", { name: "Open chat" }));
    expect(handlers.open).toHaveBeenCalledWith("hz-bo");
    await user.click(screen.getByRole("button", { name: "New message" }));
    expect(field).toHaveValue("");
    expect(field).toBeEnabled();
  });

  it("says why a send failed and retries the same request", async () => {
    mockApi({ "/api/heinzel/sessions": listing([ada]) });
    const send = vi.fn().mockResolvedValueOnce("sign-in").mockResolvedValueOnce("replied");
    renderEntry(send);
    const user = userEvent.setup();
    const field = await screen.findByRole("textbox", { name: "Message to a Heinzel" });
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Send to" })).toHaveValue("hz-ada"));
    await user.type(field, "Hello{Enter}");
    expect(await screen.findByRole("status")).toHaveTextContent(/^Not sent\. Sign in/);
    await user.click(screen.getByRole("button", { name: "Retry sending" }));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(2));
    expect(send.mock.calls[1]?.[0].requestId).toBe(send.mock.calls[0]?.[0].requestId);
    expect(await screen.findByRole("status")).toHaveTextContent("Ada replied");
  });

  it("says that a long answer is still being worked on, and opens the chat", async () => {
    mockApi({ "/api/heinzel/sessions": listing([ada]) });
    const handlers = renderEntry(vi.fn().mockResolvedValue("working"));
    const user = userEvent.setup();
    const field = await screen.findByRole("textbox", { name: "Message to a Heinzel" });
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Send to" })).toHaveValue("hz-ada"));
    await user.type(field, "Hello{Enter}");
    expect(await screen.findByText("Sent. Ada is still working on it.")).toHaveAttribute("role", "status");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled(); // nothing to send again
    await user.click(screen.getByRole("button", { name: "Open chat" }));
    expect(handlers.open).toHaveBeenCalledWith("hz-ada");
  });

  it("closes on Escape and never sends an empty message", async () => {
    mockApi({ "/api/heinzel/sessions": listing([ada]) });
    const send = vi.fn();
    const handlers = renderEntry(send);
    const user = userEvent.setup();
    await screen.findByRole("textbox", { name: "Message to a Heinzel" });
    await user.keyboard("{Enter}");
    expect(send).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    await user.keyboard("{Escape}");
    expect(handlers.close).toHaveBeenCalledOnce();
  });
});

describe("Electron menu bar panel", () => {
  it("is its own surface with the quick entry above the calendar, and reports to the preload", async () => {
    expect(menuBarSurface(new URL("https://example.test/?surface=menubar") as unknown as Location)).toBe("panel");
    expect(menuBarSurface(new URL("https://example.test/?surface=menubar-calendar") as unknown as Location)).toBe(
      "calendar",
    );
    const posted: { type: string }[] = [];
    (window as unknown as { heinzelDesktop: unknown }).heinzelDesktop = {
      menuBar: { post: (message: { type: string }) => posted.push(message) },
    };
    try {
      mockApi({
        "/api/heinzel/sessions": listing([ada]),
        "/api/org/agenda": { current: null, next: null, problem: null },
      });
      const { container } = render(<MenuBarSurface surface="panel" />);
      expect(await screen.findByRole("textbox", { name: "Message to a Heinzel" })).toBeInTheDocument();
      expect(await screen.findByRole("region", { name: "Calendar summary" })).toBeInTheDocument();
      expect(posted).toContainEqual({ type: "ready" });
      expect(posted.some((message) => message.type === "height")).toBe(true);
      await userEvent.click(screen.getByRole("button", { name: "Open calendar" }));
      expect(posted.at(-1)).toEqual({ type: "open-calendar" });
      await userEvent.keyboard("{Escape}");
      expect(posted.at(-1)).toEqual({ type: "close" });
      await expectAccessible(container);
    } finally {
      delete (window as unknown as { heinzelDesktop?: unknown }).heinzelDesktop;
    }
  });
});
