import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { keys } from "@/api/keys";
import { expectAccessible, mockApi } from "@/test/render";
import { HeinzelActions } from "./HeinzelActions";

const session = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const text = `It stops.\n\n${"word ".repeat(1500)}end`;
const action = {
  id: "a1",
  tool: "tracker_file",
  module: "tracker",
  operation: "file",
  status: "pending",
  command: "hz tracker file --text '…' 'Export stops'",
  does: "file a work item in your tracker, in your name",
  more: "",
  values: [
    { name: "Title", value: "Export stops", own: false },
    { name: "Text", value: text, own: false },
    { name: "Project", value: "App", own: false },
    { name: "Due", value: "nothing", own: true },
  ],
  arguments: { title: "Export stops", text, project: "App", note: "a\u202eb\u{e0041} c\nd", due: null },
};
const chat = {
  id: "0123456789abcdef",
  personal_session_id: session,
  context: { kind: "heinzel", ref: session },
  actions: [action],
  messages: [],
};

function show(name?: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = (newest: string) => (
    <QueryClientProvider client={client}>
      <HeinzelActions sessionId={session} name={name} refresh={newest} />
    </QueryClientProvider>
  );
  const { rerender, ...rest } = render(view("1"));
  return { goOn: () => rerender(view("2")), client, ...rest };
}
/** The API with the one card, whose decision ends as `decided`. */
const api = (decided: object = { status: "done" }) => {
  let shown = chat;
  const end = () => {
    shown = { ...chat, actions: [{ ...action, ...decided }] };
    return shown;
  };
  return mockApi({
    "/api/system/runner/chat/heinzel-actions": () => [shown],
    "/api/system/runner/chat/confirm": end,
    "/api/system/runner/chat/decline": end,
  });
};
const sent = (calls: Request[], what: string) => calls.filter((one) => new URL(one.url).pathname.endsWith(what));

describe("the approval card", () => {
  it("says who wants to do what, with every value in full, and keeps names and ids in the details", async () => {
    api();
    const { container } = show("Pip");
    const card = await screen.findByRole("region", {
      name: "Pip wants to file a work item in your tracker, in your name.",
    });
    const definition = (name: string) => within(card).getByText(name).nextElementSibling;
    expect(definition("Title")).toHaveTextContent("Export stops");
    expect(definition("Text")?.textContent).toBe(text);
    expect(definition("Project")).toHaveTextContent("App");
    expect(definition("Project")).not.toHaveClass("italic");
    expect(definition("Due")).toHaveTextContent("nothing");
    expect(definition("Due")).toHaveClass("italic"); // hz's own word, not a value that says so
    const details = within(card).getByText("Details").closest("details");
    expect(details).not.toHaveAttribute("open");
    expect(details).toHaveTextContent("Operation tracker.file, action a1");
    expect(details).toHaveTextContent(action.command);
    expect(details?.querySelector("pre")?.textContent).toContain('"note": "a\\u202eb\\udb40\\udc41 c\\nd"');
    details?.remove();
    expect(card).not.toHaveTextContent(/tracker\.file|tracker_file|\ba1\b|hz tracker/);
    await expectAccessible(container);
  });

  it("runs only on the press that names it, and says that it is done until the conversation goes on", async () => {
    const { calls } = api();
    const user = userEvent.setup();
    const { goOn } = show();
    const press = await screen.findByRole("button", { name: "File the work item" });
    expect(sent(calls, "/confirm")).toEqual([]);
    await user.click(press);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Done: file a work item in your tracker, in your name.",
    );
    const [confirmed] = sent(calls, "/confirm");
    expect(new URL(confirmed?.url ?? "http://x").searchParams.get("session")).toBe(chat.id);
    expect(new URL(confirmed?.url ?? "http://x").searchParams.get("action")).toBe("a1");
    await waitFor(() => expect(screen.queryByRole("button", { name: "File the work item" })).not.toBeInTheDocument());
    goOn();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("has the chat and the calendar read anew, so that what the press did stands there with its Undo", async () => {
    api();
    const { client } = show();
    const again = vi.spyOn(client, "invalidateQueries");
    await userEvent.click(await screen.findByRole("button", { name: "File the work item" }));
    await screen.findByRole("status");
    for (const queryKey of [keys.heinzel.session(session), keys.heinzel.hands(session), keys.org.everyWeek])
      expect(again).toHaveBeenCalledWith({ queryKey });
  });

  it("does nothing on Not now, and says so", async () => {
    const { calls } = api({ status: "declined" });
    const user = userEvent.setup();
    show();
    await user.click(await screen.findByRole("button", { name: "Not now" }));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "All right, it did not file a work item in your tracker, in your name.",
    );
    expect(sent(calls, "/confirm")).toEqual([]);
    expect(sent(calls, "/decline")).toHaveLength(1);
  });

  it("says why when what was confirmed did not work", async () => {
    api({ status: "failed", result: "Your tracker is closed." });
    const user = userEvent.setup();
    show();
    await user.click(await screen.findByRole("button", { name: "File the work item" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That did not work: Your tracker is closed.");
  });

  it("offers no Do it for a mail that nobody would get, and a way to say whom", async () => {
    const mail = {
      ...action,
      does: "send a mail",
      operation: "send_email",
      values: [
        { name: "Subject", value: "The trip", own: false },
        { name: "To", value: "empty", own: true },
      ],
      arguments: { subject: "The trip", to: "" },
    };
    mockApi({ "/api/system/runner/chat/heinzel-actions": () => [{ ...chat, actions: [mail] }] });
    const told = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <HeinzelActions sessionId={session} name="Pip" refresh="1" onTell={told} />
      </QueryClientProvider>,
    );
    const card = await screen.findByRole("region", { name: "Pip wants to send a mail." });
    expect(within(card).getByText("It has no address yet.")).toBeVisible();
    expect(within(card).queryByText("To")).toBeNull();
    expect(within(card).queryByRole("button", { name: "Do it" })).toBeNull();
    expect(within(card).getByRole("button", { name: "Not now" })).toBeEnabled();
    await userEvent.click(within(card).getByRole("button", { name: "Tell Pip whom" }));
    expect(told.mock.calls).toEqual([["Send it to "]]);
  });

  it("marks what the Heinzel only assumed, and lets the person say how it is", async () => {
    const event = {
      ...action,
      does: "use “create_event” of the connected server “home”",
      module: "mcp:1",
      tool: "mcp__home__create_event",
      operation: "create_event",
      values: [
        { name: "Title", value: "Dentist", own: false },
        { name: "Start", value: "2026-03-04T15:15", own: false },
        { name: "End", value: "2026-03-04T16:00", own: false, guessed: true },
        { name: "Location", value: "Lindenweg 4", own: false, guessed: true },
      ],
      arguments: { title: "Dentist", start: "2026-03-04T15:15", end: "2026-03-04T16:00", location: "Lindenweg 4" },
    };
    const said = vi.fn();
    const told = vi.fn();
    let shown: object = { ...chat, actions: [event] };
    mockApi({
      "/api/system/runner/chat/heinzel-actions": () => [shown],
      "/api/system/runner/chat/confirm": () => {
        shown = { ...chat, actions: [{ ...event, status: "done" }] };
        return shown;
      },
    });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <HeinzelActions sessionId={session} name="Pip" refresh="1" onTell={told} onSay={said} />
      </QueryClientProvider>,
    );
    const user = userEvent.setup();
    const card = await screen.findByRole("region", { name: "Pip wants to put an event in your calendar." });
    expect(within(card).getByText("Through home")).toBeVisible();
    const guesses = within(card).getAllByRole("button", { name: /^my guess/ });
    expect(guesses.map((one) => one.getAttribute("aria-label"))).toEqual([
      "my guess: When. Change it",
      "my guess: Location. Change it",
    ]);
    await user.click(guesses[1] as HTMLElement);
    expect(told.mock.calls).toEqual([["Location: "]]);
    // The tool's own name is for somebody who looks closer.
    const tool = within(card).getByText("It would use “create_event” of the connected server “home”.");
    expect(tool.closest("details")).not.toHaveAttribute("open");
    await user.click(within(card).getByRole("button", { name: "Put it in the calendar" }));
    await user.click(await screen.findByRole("button", { name: "Ask Pip to undo it" }));
    expect(said.mock.calls).toEqual([["Take that out of my calendar again, please: Dentist"]]);
  });

  it("shows the command itself when hz no longer knows what it would do", async () => {
    mockApi({
      "/api/system/runner/chat/heinzel-actions": () => [{ ...chat, actions: [{ ...action, does: "", values: [] }] }],
    });
    show(undefined);
    const card = await screen.findByRole("region", { name: /^Your Heinzel wants to run this command/ });
    expect(within(card).getAllByText(action.command)[0]?.closest("details")).toBeNull();
  });
});

it("never shows a chat that is bound to another Heinzel", async () => {
  mockApi({
    "/api/system/runner/chat/heinzel-actions": () => [
      { ...chat, personal_session_id: "hz-ZZZZZZZZZZZZZZZZZZZZZZZZZZ" },
    ],
  });
  show();
  expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load what this Heinzel proposed");
  expect(screen.queryByText("Export stops")).not.toBeInTheDocument();
});

it("shows nothing when nothing waits", async () => {
  const { calls } = mockApi({
    "/api/system/runner/chat/heinzel-actions": () => [{ ...chat, actions: [{ ...action, status: "done" }] }],
  });
  const { container } = show();
  await waitFor(() => expect(calls.length).toBeGreaterThan(0));
  expect(container.querySelector("section")).toBeNull();
});

it("says which card nobody pressed for a week, and offers no press on it", async () => {
  const gone = { ...action, status: "declined", result: "Nobody pressed it for a week, so it is gone.", lapsed: true };
  mockApi({ "/api/system/runner/chat/heinzel-actions": () => [{ ...chat, actions: [gone] }] });
  show("Pip");
  expect(
    await screen.findByText("Gone after a week without a press: file a work item in your tracker, in your name."),
  ).toBeVisible();
  expect(screen.queryByRole("button")).toBeNull();
});
