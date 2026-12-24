import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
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
  return { goOn: () => rerender(view("2")), ...rest };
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

  it("runs only on Do it, and says that it is done until the conversation goes on", async () => {
    const { calls } = api();
    const user = userEvent.setup();
    const { goOn } = show();
    const press = await screen.findByRole("button", { name: "Do it" });
    expect(sent(calls, "/confirm")).toEqual([]);
    await user.click(press);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Done: file a work item in your tracker, in your name.",
    );
    const [confirmed] = sent(calls, "/confirm");
    expect(new URL(confirmed?.url ?? "http://x").searchParams.get("session")).toBe(chat.id);
    expect(new URL(confirmed?.url ?? "http://x").searchParams.get("action")).toBe("a1");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Do it" })).not.toBeInTheDocument());
    goOn();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("does nothing on Don’t, and says so", async () => {
    const { calls } = api({ status: "declined" });
    const user = userEvent.setup();
    show();
    await user.click(await screen.findByRole("button", { name: "Don’t" }));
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
    await user.click(await screen.findByRole("button", { name: "Do it" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That did not work: Your tracker is closed.");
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
