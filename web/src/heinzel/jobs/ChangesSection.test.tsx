// What changed about a Heinzel, on its page and below the answer in which it changed itself, and the one press that
// takes a change back (ADR 0194). Helga's morning, on made-up data.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { keys } from "@/api/keys";
import { heardOf } from "@/api/there";
import { dataRights } from "@/test/dataRights";
import { shell } from "@/test/fixtures";
import { posted, renderPage } from "@/test/heinzelPage";
import { heinzelJobs, pip } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { ChangesSection } from "./ChangesSection";
import type { HeinzelChange, HeinzelChanges } from "./changes";
import { TurnChanges } from "./TurnChanges";

const earlier = (more: Partial<HeinzelChange> = {}): HeinzelChange => ({
  change_id: "change-12",
  at: "2026-03-04T06:25:00Z",
  by: "heinzel",
  asked: false,
  after_reading: false,
  why: "You leave the house earlier now.",
  turn_id: "turn-1",
  through: "",
  kind: "changed",
  job_id: "job-brief",
  entry_id: null,
  title: "Morning brief",
  line: "“Morning brief”: runs every day at 06:30",
  parts: [{ what: "when", was: "every day at 07:00", now: "every day at 06:30" }],
  undoes: [],
  undone: false,
  undo: { also: [], result: [{ what: "when", was: "every day at 06:30", now: "every day at 07:00" }] },
  no_undo: "",
  ...more,
});
const back = (of: HeinzelChange): HeinzelChange =>
  earlier({
    change_id: "change-13",
    by: "person",
    why: "",
    turn_id: null,
    line: "“Morning brief”: runs every day at 07:00",
    parts: of.parts.map(({ what, was, now }) => ({ what, was: now, now: was })),
    undoes: [of.change_id],
  });
const listed = (...changes: HeinzelChange[]): HeinzelChanges => ({
  session_id: pip,
  changes,
  more: false,
  elsewhere: [],
  offered: [],
  news: null,
});

/** hz as it takes a change back: that one is undone, and the Undo is a change itself. */
function hz(...changes: HeinzelChange[]) {
  let now = listed(...changes);
  return {
    "/api/heinzel/jobs": heinzelJobs(),
    "/api/heinzel/changes": () => now,
    "/api/heinzel/undo-change": async (request: Request) => {
      const { change_id, also } = (await request.clone().json()) as { change_id: string; also: string[] };
      const undone = now.changes.map((one) =>
        [change_id, ...also].includes(one.change_id) ? { ...one, undone: true, undo: null } : one,
      );
      const first = undone.find((one) => one.change_id === change_id);
      now = listed(...(first ? [back(first)] : []), ...undone);
      return now;
    },
  };
}
const show = (answers: Record<string, unknown>) => ({
  ...mockApi(answers),
  ...renderPage(<ChangesSection sessionId={pip} name="Helga" revision={1} />),
});
const rows = async () => (await screen.findAllByText(/^“/)).map((one) => one.closest("li") as HTMLElement);

beforeEach(() => {
  localStorage.clear();
  sessionStorage.setItem("hz.token", "test-token");
});

it("says who changed what, when and why, with before and after a press away", async () => {
  const { container } = show(hz(earlier()));
  const [row] = await rows();
  expect(row).toHaveTextContent("Helga, on 4 March at 07:25");
  expect(row).toHaveTextContent("Helga's reason:");
  expect(row).toHaveTextContent("You leave the house earlier now.");
  await userEvent.click(within(row as HTMLElement).getByText("Before and after"));
  const before = within(row as HTMLElement).getByText("Until now:", { exact: false });
  expect(before).toBeVisible();
  expect(before).toHaveTextContent("Until now: every day at 07:00");
  await expectAccessible(container);
});

it("takes a change back with one press, and says that this is a change too", async () => {
  const { calls } = show(hz(earlier()));
  await userEvent.click(await screen.findByRole("button", { name: /^Undo: “Morning brief”/ }));
  expect(await screen.findByText("Undone")).toBeVisible();
  const [first] = await rows();
  expect(first).toHaveTextContent("You took a change back");
  expect(await posted(calls, "/undo-change")[0]?.json()).toEqual({
    session_id: pip,
    change_id: "change-12",
    also: [],
    newest: "change-12",
  });
});

it("names the later changes that would go too, and does nothing before a second press", async () => {
  const also = [{ change_id: "change-15", line: "“Morning brief”: runs every day at 05:00" }];
  const result = [{ what: "when" as const, was: "every day at 05:00", now: "every day at 07:00" }];
  const { calls } = show(hz(earlier({ undo: { also, result } })));
  const button = await screen.findByRole("button", { name: /^Undo: / });
  await userEvent.click(button);
  const question = screen.getByRole("alertdialog", { name: "Undo this too?" });
  expect(question).toHaveTextContent("“Morning brief”: runs every day at 05:00");
  expect(question).toHaveTextContent("Then it is like this:");
  expect(question).toHaveTextContent("every day at 07:00");
  await userEvent.click(within(question).getByRole("button", { name: "Keep it" }));
  expect(button).toHaveFocus();
  expect(posted(calls, "/undo-change")).toHaveLength(0);
  await userEvent.click(button);
  await userEvent.click(screen.getByRole("button", { name: "Undo all of it" }));
  await waitFor(() => expect(posted(calls, "/undo-change")).toHaveLength(1));
  expect(await posted(calls, "/undo-change")[0]?.json()).toMatchObject({ also: ["change-15"] });
});

it("says what will stand before it takes back a change that something else has covered since", async () => {
  // The change set 06:30, and it is 09:00 today, because an Undo that came later put that back.
  const result = [{ what: "when" as const, was: "every day at 09:00", now: "every day at 07:00" }];
  const { calls } = show(hz(earlier({ undo: { also: [], result } })));
  await userEvent.click(await screen.findByRole("button", { name: /^Undo: / }));
  const question = screen.getByRole("alertdialog", { name: "Undo this now?" });
  expect(question).toHaveTextContent("every day at 07:00");
  expect(posted(calls, "/undo-change")).toHaveLength(0);
  await userEvent.click(within(question).getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(posted(calls, "/undo-change")).toHaveLength(1));
});

it("shows hz's reason when a change can't be taken back, and what stands now", async () => {
  const refused = { status: 400, body: { error: "This is not what you saw; look at the changes again" } };
  const { calls } = show({ ...hz(earlier()), "/api/heinzel/undo-change": refused });
  await userEvent.click(await screen.findByRole("button", { name: /^Undo: / }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Not undone. This is not what you saw");
  const reads = () => calls.filter((call) => new URL(call.url).pathname === "/api/heinzel/changes");
  await waitFor(() => expect(reads().length).toBeGreaterThan(1));
});

it("marks what was written after a read, writes out what nobody would see, and has no Undo where hz has none", async () => {
  const gone = "This job was removed since; undo that first";
  const line = "“Morning brief”: other words for what to do\u202e";
  show(hz(earlier({ why: "", asked: true, after_reading: true, line, undo: null, no_undo: gone })));
  const [row] = await rows();
  expect(row).toHaveTextContent("Helga, with your yes, on 4 March at 07:25");
  expect(row).toHaveTextContent("Is this what you want?");
  expect(row).toHaveTextContent("what to do\\u{202e}");
  expect(row).toHaveTextContent(`${gone}.`);
  expect(within(row as HTMLElement).queryByRole("button")).toBeNull();
});

it("shows five, then all of them; and nothing at all while nothing has changed", async () => {
  const many = Array.from({ length: 7 }, (_, at) => earlier({ change_id: `change-${20 - at}` }));
  const { unmount } = show(hz(...many));
  expect(await rows()).toHaveLength(5);
  await userEvent.click(screen.getByRole("button", { name: "Show all 7" }));
  expect(await rows()).toHaveLength(7);
  unmount();
  const { calls } = show(hz());
  await waitFor(() => expect(calls.length).toBeGreaterThan(1));
  expect(screen.queryByRole("heading", { name: "Changes" })).toBeNull();
});

it("puts Undo below the answer in which the Heinzel changed itself, and asks for nothing in any other chat", async () => {
  const chat = (changed: boolean) => ({
    ...shell,
    ...dataRights(pip),
    ...hz(earlier()),
    "/api/system/runner/chat/heinzel-actions": () => [],
    "/api/heinzel/session": {
      session_id: pip,
      heinzel_id: pip,
      name: "Helga",
      messages: [
        { id: "message-1", seq: 1, role: "user", text: "Make it 06:30", status: "completed" },
        { id: "r", seq: 2, role: "assistant", turn_id: "turn-1", text: "Done.", status: "completed", changed },
      ],
    },
  });
  const first = mockApi(chat(false));
  const view = renderAt(`/heinzel?chat=${pip}`);
  expect(await screen.findByText("Done.")).toBeInTheDocument();
  expect(first.calls.filter((call) => call.url.includes("/heinzel/changes"))).toHaveLength(0);
  view.unmount();
  const { calls } = mockApi(chat(true));
  renderAt(`/heinzel?chat=${pip}`);
  await userEvent.click(await screen.findByRole("button", { name: /^Undo: “Morning brief”/ }));
  expect(await screen.findByText("Undone")).toBeInTheDocument();
  expect(posted(calls, "/undo-change")).toHaveLength(1);
});

it("has an Undo for the next change too, also seconds after the one before", async () => {
  let now = listed(earlier());
  mockApi({ "/api/heinzel/changes": () => now });
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: 30_000 } } }); // as the app keeps answers
  const chat = (...turns: string[]) => (
    <QueryClientProvider client={client}>
      {turns.map((turn) => (
        <TurnChanges key={turn} sessionId={pip} turnId={turn} />
      ))}
    </QueryClientProvider>
  );
  const { rerender } = render(chat("turn-1"));
  // Its place is taken from the start, so that nothing moves below the message box.
  expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
  expect(await screen.findByRole("button", { name: /06:30/ })).toBeEnabled();
  const next = earlier({ change_id: "change-14", turn_id: "turn-2", line: "“Morning brief”: runs every day at 09:00" });
  now = listed(next, earlier());
  rerender(chat("turn-1", "turn-2"));
  expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
  expect(await screen.findByRole("button", { name: /09:00/ })).toBeEnabled();
});

const button = {
  turn_id: "turn-2",
  session_id: pip,
  label: "Changed at 15:22: Fiete wears a blue hat",
  will_be: "Undo brings back the red hat.",
  done: "Undone. The red hat is back.",
  digest: "a".repeat(64),
};
const withButton = (one = button): HeinzelChanges => ({ ...listed(), offered: [one] });

/** Two answers of a chat; the button belongs under the second. */
function twoAnswers() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(keys.heinzel.jobs(pip), heinzelJobs()); // the chat has read it for its cards
  const answers = (newest: boolean) => (
    <QueryClientProvider client={client}>
      <TurnChanges sessionId={pip} turnId="turn-1" newest={false} />
      <TurnChanges sessionId={pip} turnId="turn-2" newest={newest} />
    </QueryClientProvider>
  );
  const shown = render(answers(true));
  return { ...shown, goesOn: () => shown.rerender(answers(false)) };
}

it("says where the one Undo is for a Heinzel on another computer, and has no button that is refused", async () => {
  heardOf([
    { id: pip, connection: "conn-1", workspace: "birch", chats: true } as Parameters<typeof heardOf>[0][number],
  ]);
  try {
    mockApi({ [`/api/there/conn-1/${pip}/heinzel/changes`]: withButton() });
    twoAnswers();
    expect(await screen.findByText("Undo is on birch.")).toBeInTheDocument();
    expect(screen.getByText(`${button.label}. ${button.will_be}`)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Undo/ })).not.toBeInTheDocument();
  } finally {
    heardOf([]);
  }
});

it("has one Undo after somebody else's words, which says what it takes back and how it is then", async () => {
  const { calls } = mockApi({
    "/api/heinzel/changes": withButton(),
    "/api/heinzel/undo-offered": listed(),
  });
  const { container } = twoAnswers();
  const undo = await screen.findByRole("button", { name: `Undo: ${button.label}` });
  expect(undo).toHaveAccessibleDescription(`${button.label}. ${button.will_be}`);
  expect(undo).not.toHaveFocus();
  await waitFor(() => expect(screen.getAllByRole("button")).toHaveLength(1));
  await waitFor(() => expect(undo).toBeEnabled());
  await expectAccessible(container);
  await userEvent.click(undo);
  expect(await screen.findByRole("status")).toHaveTextContent("Undone. The red hat is back.");
  expect(screen.queryByRole("button")).toBeNull();
  const [sent] = posted(calls, "/undo-offered");
  expect(await sent?.json()).toEqual({ session_id: pip, turn_id: "turn-2", digest: button.digest });
});

it("puts a second Enter or tap on nothing: the words have the focus, and the place stays as high as it was", async () => {
  const high = vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(76);
  try {
    const { calls } = mockApi({ "/api/heinzel/changes": withButton(), "/api/heinzel/undo-offered": listed() });
    const { goesOn } = twoAnswers();
    const undo = await screen.findByRole("button", { name: `Undo: ${button.label}` });
    await waitFor(() => expect(undo).toBeEnabled());
    undo.focus();
    await userEvent.keyboard("{Enter}");
    const done = await screen.findByRole("status");
    await waitFor(() => expect(done).toHaveFocus());
    expect(done.parentElement).toHaveStyle({ minHeight: "76px" });
    await userEvent.keyboard("{Enter} ");
    expect(posted(calls, "/undo-offered")).toHaveLength(1);
    goesOn();
    expect(done.parentElement).not.toHaveStyle({ minHeight: "76px" });
  } finally {
    high.mockRestore();
  }
});

it("says no more than Undone where hz has no words for what is back", async () => {
  mockApi({ "/api/heinzel/changes": withButton({ ...button, done: "" }), "/api/heinzel/undo-offered": listed() });
  twoAnswers();
  const undo = await screen.findByRole("button", { name: `Undo: ${button.label}` });
  await waitFor(() => expect(undo).toBeEnabled());
  await userEvent.click(undo);
  expect((await screen.findByRole("status")).textContent).toBe("Undone");
});

it("takes no press in its first moment, nor when it says something else since", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    const { calls } = mockApi({ "/api/heinzel/changes": withButton(), "/api/heinzel/undo-offered": listed() });
    twoAnswers();
    const undo = await screen.findByRole("button", { name: `Undo: ${button.label}` });
    expect(undo).toBeDisabled();
    undo.click();
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(undo).toBeDisabled();
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(undo).toBeEnabled();
    expect(posted(calls, "/undo-offered")).toHaveLength(0);
  } finally {
    vi.useRealTimers();
  }
});

it("says why when it is not what stands there any more, and shows what stands now", async () => {
  let now = withButton();
  mockApi({
    "/api/heinzel/changes": () => now,
    "/api/heinzel/undo-offered": () => {
      now = withButton({ ...button, label: "Changed at 15:30: the name", digest: "b".repeat(64) });
      return Response.json({ detail: "This is not what you saw" }, { status: 409 });
    },
  });
  twoAnswers();
  const undo = await screen.findByRole("button", { name: `Undo: ${button.label}` });
  await waitFor(() => expect(undo).toBeEnabled());
  await userEvent.click(undo);
  expect(await screen.findByRole("alert")).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "Undo: Changed at 15:30: the name" })).toBeDisabled();
});

it("says so below the older answer once its change was taken back in words, in an answer that changed nothing", async () => {
  let messages: object[] = [
    { id: "message-1", seq: 1, role: "user", text: "A green hat", status: "completed" },
    { id: "r", seq: 2, role: "assistant", turn_id: "turn-1", text: "It is green.", status: "completed", changed: true },
  ];
  let now = listed(earlier());
  mockApi({
    ...shell,
    ...dataRights(pip),
    "/api/heinzel/jobs": heinzelJobs(),
    "/api/heinzel/changes": () => now,
    "/api/system/runner/chat/heinzel-actions": () => [],
    "/api/heinzel/session": () => ({ session_id: pip, heinzel_id: pip, name: "Helga", messages }),
  });
  const { client } = renderAt(`/heinzel?chat=${pip}`);
  expect(await screen.findByRole("button", { name: /^Undo: “Morning brief”/ })).toBeEnabled();
  now = listed(back(earlier()), earlier({ undone: true, undo: null }));
  messages = [
    ...messages,
    { id: "message-2", seq: 3, role: "user", text: "Take the hat back", status: "completed" },
    { id: "r2", seq: 4, role: "assistant", turn_id: "turn-2", text: "It is red.", status: "completed" },
  ];
  await act(() => client.invalidateQueries({ queryKey: keys.heinzel.session(pip) }));
  expect(await screen.findByText("It is red.")).toBeInTheDocument();
  expect(await screen.findByText("Undone")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
});

it("says below the answer when Undo brought back a task whose end has passed", async () => {
  const change = earlier({ job_id: null, entry_id: "own-1", undone: true, undo: null });
  const result = {
    ...back(change),
    job_id: null,
    entry_id: "own-1",
    line: "This task is over because its end has passed.",
  };
  mockApi({ "/api/heinzel/changes": listed(result, change) });
  renderPage(<TurnChanges sessionId={pip} turnId="turn-1" />);
  expect(await screen.findByRole("status")).toHaveTextContent(result.line);
});
