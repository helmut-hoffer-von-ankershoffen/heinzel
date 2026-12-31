import { fireEvent, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { shell } from "@/test/fixtures";
import { expectPane, expectReadmeRow } from "@/test/pane";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const sessions = [
  {
    session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV",
    name: "Morning check",
    state: "awake",
    activity: "idle",
    last_seq: 4,
    appearance: { age: "old", build: "round", hat: "blue" },
  },
  {
    session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW",
    name: "Quiet helper",
    state: "paused",
    activity: "paused",
    last_seq: 2,
  },
  {
    session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAX",
    name: "Waiting helper",
    state: "waiting",
    activity: "waiting_for_you",
    last_seq: 3,
  },
  { session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAY", name: "New helper", state: "proposed", activity: "idle", last_seq: 0 },
];

describe("The durable Heinzel footer control", () => {
  it("matches its README row: empty status; divider; [+ Create a personal Heinzel] [chat] (43q.1)", async () => {
    mockApi({ ...shell, "/api/heinzel/sessions": { sessions: [] } });
    renderAt("/doctor");
    fireEvent.click(await screen.findByRole("button", { name: "0 Heinzelmännchen, off" }));
    const panel = await screen.findByRole("region", { name: "Heinzelmännchen" });
    await within(panel).findByText("No Heinzels yet.");
    expectReadmeRow(panel, "Create a personal Heinzel", ["Open chat"]);
  });

  it("leads with Open chat once Heinzels exist (43q.1)", async () => {
    mockApi({ ...shell, "/api/heinzel/sessions": { sessions } });
    renderAt("/doctor");
    fireEvent.click(await screen.findByRole("button", { name: "4 Heinzelmännchen, off" }));
    const panel = await screen.findByRole("region", { name: "Heinzelmännchen" });
    await within(panel).findByRole("list", { name: "Your Heinzels" });
    expectReadmeRow(panel, "Open chat", []);
  });

  it("counts persisted sessions and reports only lifecycle states returned by the service", async () => {
    mockApi({ ...shell, "/api/heinzel/sessions": { sessions } });
    renderAt("/doctor");
    const button = await screen.findByRole("button", { name: "4 Heinzelmännchen, off" });
    fireEvent.click(button);
    const panel = await screen.findByRole("region", { name: "Heinzelmännchen" });
    expect(within(panel).queryByText(/^\d+ personal Heinzels?$/)).not.toBeInTheDocument();
    expect(within(panel).getByText("Active", { selector: "dt" }).nextElementSibling).toHaveTextContent("1");
    expect(within(panel).getByText("Paused", { selector: "dt" }).nextElementSibling).toHaveTextContent("1");
    expect(within(panel).getByText("Needs attention", { selector: "dt" }).nextElementSibling).toHaveTextContent("1");
    // A count of nothing is no news, and "proposed" is no word for a person.
    expect(within(panel).queryByText("Asleep", { selector: "dt" })).not.toBeInTheDocument();
    expect(within(panel).queryByText("Proposed")).not.toBeInTheDocument();
    // Each Heinzel is listed with its own look and its state in words.
    const rows = within(within(panel).getByRole("list", { name: "Your Heinzels" })).getAllByRole("listitem");
    expect(rows).toHaveLength(4);
    expect(rows[0]).toHaveTextContent("Morning check");
    // The row word is the computed state, the same in the header, the switcher and the Heinzels page.
    expect(rows[0]).toHaveTextContent("Idle");
    expect(rows[1]).toHaveTextContent("Paused");
    expect(rows[2]).toHaveTextContent("Waiting for you");
    expect(rows[0]?.querySelector('svg[data-view="bust"] [fill="#1E88E5"]')).not.toBeNull();
    expect(rows[3]).toHaveTextContent("New");
    expect(button.querySelectorAll('svg[data-view="bust"]')).toHaveLength(3);
    // Content first, then the divider and the one bottom row of buttons with icon and text (design/README.md).
    await expectPane(panel);
    const row = within(panel).getByRole("group", { name: "Actions" });
    const chat = within(row).getByRole("link", { name: "Open chat" });
    expect(chat).toHaveAttribute("href", "/");
    // The only action leads with its words (design/README.md, "Actions").
    expect(chat).toHaveTextContent("Open chat");
    expect(chat.querySelector("svg")).not.toBeNull();
  });

  it("leaves out who is retired, and keeps one that has no check-in", async () => {
    const helmi = { ...sessions[3], name: "Helmi", mood: { state: "happy", because: "", at: null } };
    const retired = Array.from({ length: 29 }, (_, index) => ({
      ...{ session_id: `hz-01ARZ3NDEKTSV4RRFFQ69G5G${String(index).padStart(2, "0")}`, name: `Pip ${index}` },
      ...{ state: "retired", activity: "idle", last_seq: 9 },
    }));
    mockApi({ ...shell, "/api/heinzel/sessions": { sessions: [...retired, helmi] } });
    renderAt("/doctor");
    const button = await screen.findByRole("button", { name: "1 Heinzelmännchen, off" });
    expect(button.querySelectorAll('svg[data-view="bust"]')).toHaveLength(1);
    fireEvent.click(button);
    const panel = await screen.findByRole("region", { name: "Heinzelmännchen" });
    expect(within(panel).queryByText("1 personal Heinzel")).not.toBeInTheDocument();
    expect(within(panel).getAllByRole("listitem")).toHaveLength(1);
    expect(within(panel).getByRole("button", { name: /^Chat with Helmi, / })).toBeInTheDocument();
    expect(panel).not.toHaveTextContent(/Pip|Retired|Proposed/);
  });

  it("offers a new one when all are retired", async () => {
    mockApi({ ...shell, "/api/heinzel/sessions": { sessions: [{ ...sessions[0], state: "retired" }] } });
    renderAt("/doctor");
    fireEvent.click(await screen.findByRole("button", { name: "0 Heinzelmännchen, off" }));
    const panel = await screen.findByRole("region", { name: "Heinzelmännchen" });
    expect(within(panel).getByText("No active Heinzels. All of them are retired.")).toBeInTheDocument();
    expectReadmeRow(panel, "Create a personal Heinzel", ["Open chat"]);
  });

  it("shows zero for an authoritative empty persisted list", async () => {
    mockApi({ ...shell, "/api/heinzel/sessions": { sessions: [] } });
    renderAt("/doctor");
    expect(await screen.findByRole("button", { name: "0 Heinzelmännchen, off" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "0 Heinzelmännchen, off" }));
    expect(await screen.findByText("No Heinzels yet.")).toBeInTheDocument();
    // The empty state's action is the pane's primary button in the bottom row under the divider.
    const panel = screen.getByRole("region", { name: "Heinzelmännchen" });
    await expectPane(panel);
    // One row: Create leads, and Open chat says its words too while there is room for them.
    const row = within(panel).getByRole("group", { name: "Actions" });
    const [create, chat] = [...row.querySelectorAll("a, button")];
    expect(create).toHaveTextContent("Create a personal Heinzel");
    expect(chat).toHaveTextContent("Open chat");
    expect(within(row).getByRole("link", { name: "Create a personal Heinzel" })).not.toHaveClass("underline");
  });

  it("opens the box for a new Heinzel without creating one", async () => {
    const { calls } = mockApi({ ...shell, "/api/heinzel/sessions": { sessions: [] } });
    renderAt("/doctor");
    fireEvent.click(await screen.findByRole("button", { name: "0 Heinzelmännchen, off" }));
    const panel = await screen.findByRole("region", { name: "Heinzelmännchen" });
    fireEvent.click(within(panel).getByRole("link", { name: "Create a personal Heinzel" }));
    // Nobody exists until the first message is sent.
    expect(await screen.findByRole("textbox", { name: "What should Helmi do for you?" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(calls.some((item) => new URL(item.url).pathname.endsWith("/new-chat"))).toBe(false);
  });

  it("shows a loading placeholder without implying a count before the persisted list arrives", async () => {
    let finish: (response: Response) => void = () => {};
    mockApi({
      ...shell,
      "/api/system/info": { version: "0.7.12", modules: [] },
      "/api/system/ui/status": [],
      "/api/heinzel/sessions": { sessions: [] },
    });
    const normalFetch = globalThis.fetch;
    vi.stubGlobal(
      "fetch",
      vi.fn((input: Request) => {
        if (new URL(input.url).pathname === "/api/heinzel/sessions")
          return new Promise<Response>((resolve) => {
            finish = resolve;
          });
        return normalFetch(input);
      }),
    );
    renderAt("/doctor");
    const button = await screen.findByRole("button", { name: "… Heinzelmännchen, off" });
    fireEvent.click(button);
    // The chat beside the screen is loading the same list; this placeholder is the footer panel's.
    const panel = await screen.findByRole("region", { name: "Heinzelmännchen" });
    expect(await within(panel).findByText("Loading…")).toHaveAttribute("role", "status");
    finish(Response.json({ sessions: [] }));
    expect(await screen.findByRole("button", { name: "0 Heinzelmännchen, off" })).toBeInTheDocument();
  });

  it("does not reuse or invent a count when the persisted list cannot be read", async () => {
    mockApi({ ...shell, "/api/heinzel/sessions": { status: 503, body: { error: "unavailable" } } });
    renderAt("/doctor");
    const button = await screen.findByRole("button", { name: "? Heinzelmännchen, error" });
    fireEvent.click(button);
    const panel = await screen.findByRole("region", { name: "Heinzelmännchen" });
    expect(within(panel).getByRole("status")).toHaveTextContent("System health could not be refreshed.");
    expect(within(panel).getByRole("button", { name: "Try again — Refresh failed" })).toBeInTheDocument();
    expect(within(panel).queryByText(/personal Heinzels/)).not.toBeInTheDocument();
  });

  it("opens the chat with exactly the Heinzel whose row is pressed, and closes the pane", async () => {
    // Two of one name: the id decides.
    const twins = sessions.slice(0, 2).map((session) => ({ ...session, name: "Morning check" }));
    mockApi({ ...shell, "/api/heinzel/sessions": { sessions: twins } });
    const { router } = renderAt("/doctor");
    fireEvent.click(await screen.findByRole("button", { name: "2 Heinzelmännchen, off" }));
    const panel = await screen.findByRole("region", { name: "Heinzelmännchen" });
    const rows = await within(panel).findAllByRole("button", { name: /^Chat with Morning check, / });
    expect(rows).toHaveLength(2);
    expect(rows[1]).toHaveAccessibleName("Chat with Morning check, Paused");
    expect(rows[1]).toHaveClass("min-h-11", "w-full");
    await expectPane(panel);
    fireEvent.click(rows[1] as HTMLElement);
    expect(new URLSearchParams(router.state.location.search).get("chat")).toBe(twins[1]?.session_id);
    expect(router.state.location.pathname).toBe("/doctor");
    expect(screen.queryByRole("region", { name: "Heinzelmännchen" })).not.toBeInTheDocument();
  });
});
