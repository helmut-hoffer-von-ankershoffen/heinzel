import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { keys } from "@/api/keys";
import { parseEvents } from "@/api/stream";
import { takeNews } from "@/heinzel/news";
import { base, empty } from "@/test/chat";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

afterEach(() => {
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

describe("ChatPanel", () => {
  it("clears the prior agent links when creating another Heinzel from the switcher", async () => {
    const previous = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
    const next = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
    const oldChat = { ...empty, personal_session_id: previous };
    const { calls } = mockApi({
      ...base,
      "/api/heinzel/session": (request: Request) => {
        const id = new URL(request.url).searchParams.get("session_id");
        return {
          session_id: id,
          heinzel_id: id,
          name: id === next ? "New personal Heinzel" : "Previous Heinzel",
          messages: [],
        };
      },
      "/api/heinzel/new-chat": { session_id: next, heinzel_id: next, name: "New personal Heinzel", messages: [] },
      "/api/heinzel/sessions": { sessions: [{ session_id: previous, name: "Previous Heinzel", state: "awake" }] },
      "/api/heinzel/chat": async (request: Request) => {
        const { request_id } = await request.json();
        return { session_id: next, request_id, disposition: "queued", inbox_position: 1 };
      },
      "/api/heinzel/answer-chat": async (request: Request) => {
        const { request_id } = await request.json();
        return { session_id: next, request_id, message: { id: "answer", seq: 2, role: "assistant" } };
      },
      "/api/system/runner/chat/show": oldChat,
    });
    const user = userEvent.setup();
    renderAt(
      `/doctor?chat=${previous}&agent-chat=${oldChat.id}&approval-chat=${oldChat.id}&approval-request=old&agent-open-request=old`,
    );
    await user.click(await screen.findByRole("button", { name: /^Previous Heinzel.*\. Switch Heinzel$/ }));
    await user.click(await screen.findByRole("button", { name: "New Heinzel" }));
    // The first message makes it and opens its conversation; no name and no look is asked for before.
    await user.type(await screen.findByLabelText("What should Helmi do for you?"), "Look after the garden{Enter}");
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await panel.findByRole("button", { name: /^New personal Heinzel.*\. Switch Heinzel$/ })).toBeInTheDocument();
    await user.type(await panel.findByLabelText("Message New personal Heinzel"), "Keep this in the new conversation");
    await waitFor(() => expect(panel.getByRole("button", { name: "Send" })).toBeEnabled());
    const created = calls.findIndex((request) => new URL(request.url).pathname.endsWith("/heinzel/new-chat"));
    expect(
      calls.slice(created + 1).some((request) => new URL(request.url).pathname.endsWith("/runner/chat/show")),
    ).toBe(false);
  });

  it("keeps the new Heinzel's chat, and what is typed in it, when Start links it", async () => {
    const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
    let created = false;
    mockApi({
      ...base,
      "/api/heinzel/new-chat": () => {
        created = true;
        return { session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [] };
      },
      "/api/heinzel/sessions": () => ({
        sessions: created
          ? [{ session_id: helmi, name: "Helmi", state: "awake", last_seq: 0, updated_at: "2026-11-14T09:00:00Z" }]
          : [],
      }),
      "/api/heinzel/session": { session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [] },
    });
    const user = userEvent.setup();
    renderAt("/doctor");
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    await user.click(await panel.findByRole("button", { name: "Choose a name and a look first" }));
    await user.click(panel.getByRole("button", { name: "Start" }));
    const composer = await panel.findByLabelText("Message Helmi");
    await waitFor(() => expect(composer).toBeEnabled());
    await user.type(composer, "Hello right after Start");
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50));
    });
    // One chat instance from Start on: the composer the person typed in is still the one shown, with their words.
    expect(panel.getByLabelText("Message Helmi")).toHaveValue("Hello right after Start");
    expect(panel.getByLabelText("Message Helmi")).toBe(composer);
  });

  it("keeps the new Heinzel's chat in the address of somebody who goes on the moment it shows", async () => {
    const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
    let created = false;
    mockApi({
      ...base,
      "/api/heinzel/new-chat": () => {
        created = true;
        return { session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [] };
      },
      "/api/heinzel/sessions": () => ({
        sessions: created ? [{ session_id: helmi, name: "Helmi", state: "awake", last_seq: 0 }] : [],
      }),
      "/api/heinzel/session": { session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [] },
    });
    const user = userEvent.setup();
    const { router } = renderAt("/doctor");
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    await user.click(await panel.findByRole("button", { name: "Choose a name and a look first" }));
    // The first paint with these buttons is pressed at once, as quickly as the busiest browser lets anybody.
    const pressed = new Set<string>();
    const press = new MutationObserver(() => {
      for (const button of document.querySelectorAll<HTMLButtonElement>("button")) {
        const name = button.getAttribute("aria-label") ?? button.textContent ?? "";
        const next = pressed.size ? /^Make it large$/ : /^Look inside$/;
        if (pressed.size < 2 && next.test(name)) {
          pressed.add(name);
          button.click();
        }
      }
    });
    press.observe(document.body, { childList: true, subtree: true });
    await user.click(panel.getByRole("button", { name: "Start" }));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/heinzel/${helmi}`));
    press.disconnect();
    expect(new URLSearchParams(router.state.location.search).get("chat")).toBe(helmi);
  });

  it("leaves somebody on the page who went back to it before hz had confirmed the new Heinzel", async () => {
    vi.stubGlobal("innerWidth", 390);
    const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
    let confirm = () => {};
    const confirmed = new Promise<void>((resolve) => {
      confirm = resolve;
    });
    let created = false;
    mockApi({
      ...base,
      "/api/heinzel/new-chat": () => {
        created = true;
        return { session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [] };
      },
      "/api/heinzel/sessions": () => ({
        sessions: created ? [{ session_id: helmi, name: "Helmi", state: "awake", last_seq: 0 }] : [],
      }),
      "/api/heinzel/session": { session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [] },
      "/api/heinzel/set-role": async () => {
        await confirmed;
        return { session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [] };
      },
    });
    const user = userEvent.setup();
    const { router, client } = renderAt("/doctor");
    await user.click(await screen.findByRole("tab", { name: "Chat" }));
    await user.click(await screen.findByRole("button", { name: "Choose a name and a look first" }));
    await user.type(screen.getByLabelText("What is it there for?"), "The garden");
    await user.click(screen.getByRole("button", { name: "Start" }));
    await waitFor(() => expect(created).toBe(true));
    // hz tells every window of the new one, before the press on Start has all its answers.
    await act(() => client.invalidateQueries({ queryKey: keys.heinzel.sessions }));
    await screen.findByLabelText("Message Helmi");
    await user.click(screen.getByRole("button", { name: "Back to the page" }));
    await act(() => router.navigate("/doctor?inside=done", { replace: true }));
    expect(new URLSearchParams(router.state.location.search).has("chat"), "not confirmed yet").toBe(false);
    await act(async () => confirm());
    await waitFor(() => expect(new URLSearchParams(router.state.location.search).get("chat")).toBe(helmi));
    expect(new URLSearchParams(router.state.location.search).get("inside")).toBe("done");
    expect(screen.queryByRole("button", { name: "Back to the page" })).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Page" })).toHaveAttribute("aria-selected", "true");
  });

  it("opens the Heinzel that is open large, not the one talked to before", async () => {
    const karl = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
    const lotte = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
    const names: Record<string, string> = { [karl]: "Karl", [lotte]: "Lotte" };
    localStorage.setItem("hz.chat.heinzel", karl);
    mockApi({
      ...base,
      "/api/heinzel/session": (request: Request) => {
        const id = new URL(request.url).searchParams.get("session_id") ?? "";
        return { session_id: id, heinzel_id: id, name: names[id], messages: [] };
      },
      "/api/heinzel/sessions": {
        sessions: [karl, lotte].map((id) => ({ session_id: id, name: names[id], state: "awake" })),
      },
    });
    const first = renderAt(`/heinzel/${lotte}`);
    expect(await screen.findByLabelText("Message Lotte")).toBeInTheDocument();
    expect(screen.queryByLabelText("Message Karl")).toBeNull();
    first.unmount();
    // The chat and the large view beside it are about the same one, whatever chat a link names.
    const { router } = renderAt(`/heinzel/${lotte}?chat=${karl}`);
    expect(await screen.findByLabelText("Message Lotte")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe(`/heinzel/${lotte}`);
    expect(screen.queryByLabelText("Message Karl")).toBeNull();
    localStorage.clear();
  });

  it("keeps the chat of a deleted Heinzel until what came of it is read, though the list has it no more", async () => {
    const desk = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
    const keeper = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
    const names: Record<string, string> = { [desk]: "Desk", [keeper]: "Keeper" };
    const state = (id: string) => (id === desk ? "retired" : "awake");
    mockApi({
      ...base,
      "/api/heinzel/session": (request: Request) => {
        const id = new URL(request.url).searchParams.get("session_id") ?? "";
        return { session_id: id, heinzel_id: id, name: names[id], state: state(id), messages: [] };
      },
      "/api/heinzel/sessions": {
        sessions: [desk, keeper].map((id) => ({ session_id: id, name: names[id], state: state(id) })),
      },
      "/api/heinzel/deletion-preview": { jobs: [], files: 0 },
      "/api/heinzel/delete-for-good": {
        session_id: desk,
        unclear_chats: [{ name: "0123456789abcdef", changed: "2026-11-14T09:00:00Z" }],
      },
    });
    const user = userEvent.setup();
    const { client } = renderAt(`/heinzel/${desk}`);
    await user.click(await screen.findByRole("button", { name: "Delete Desk for good…" }));
    const sure = await screen.findByRole("button", { name: "Delete for good" });
    await waitFor(() => expect(sure).toBeEnabled());
    await user.click(sure);
    await screen.findByRole("alertdialog", { name: "Desk is deleted" });
    act(() => takeNews(client, { number: 1001, all: false, heinzels: [], gone: [desk], shared: [] }, 1000));
    await act(() => new Promise((resolve) => setTimeout(resolve, 50)));
    const after = within(screen.getByRole("alertdialog", { name: "Desk is deleted" }));
    expect(after.getByRole("button", { name: "Delete that chat, too" })).toBeEnabled();
    await user.click(after.getByRole("button", { name: "Close" }));
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await panel.findByRole("button", { name: /^Keeper.*\. Switch Heinzel$/ })).toBeInTheDocument();
  });

  it("keeps the open chat and what is typed in it when a refresh of the list fails", async () => {
    const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
    let up = true;
    const { calls } = mockApi({
      ...base,
      "/api/heinzel/sessions": () =>
        up
          ? {
              sessions: [
                { session_id: helmi, name: "Helmi", state: "awake", last_seq: 0, updated_at: "2026-11-14T09:00:00Z" },
              ],
            }
          : new Response("busy", { status: 503 }),
      "/api/heinzel/session": { session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [] },
    });
    const user = userEvent.setup();
    renderAt("/doctor");
    const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
    const composer = await panel.findByLabelText("Message Helmi");
    await waitFor(() => expect(composer).toBeEnabled());
    await user.type(composer, "Half a sentence");
    up = false;
    const lists = () => calls.filter((call) => new URL(call.url).pathname === "/api/heinzel/sessions").length;
    const before = lists();
    await user.click(screen.getByRole("button", { name: /^Refresh/ }));
    await waitFor(() => expect(lists()).toBeGreaterThan(before));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50));
    });
    expect(panel.queryByText("Your Heinzels could not be loaded.")).not.toBeInTheDocument();
    expect(panel.getByLabelText("Message Helmi")).toBe(composer);
    expect(composer).toHaveValue("Half a sentence");
  });
});

describe("parseEvents", () => {
  it("returns complete events and keeps a partial one for the next chunk", () => {
    const { events, rest } = parseEvents('event: text\ndata: {"text":"Hi"}\n\nevent: result\ndata: {"da');
    expect(events).toEqual([{ event: "text", data: { text: "Hi" } }]);
    expect(rest).toBe('event: result\ndata: {"da');
  });
});
