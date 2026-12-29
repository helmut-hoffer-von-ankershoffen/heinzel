// "Done" inside a Heinzel: files, ended tasks and calls, each opened to what is behind it, small beside the chat and
// whole on the page.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { timeOfDay } from "@/lib/dayTime";
import { snapshot } from "@/test/heinzelPage";
import { mockApi } from "@/test/render";
import Done from "./Done";

const id = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = "2026-12-20T09:12:00Z";
const why = { turn: "t1", by: "person", asked: "Write my list", job: "", at };
const file = (number: number, more: object = {}) => ({
  ...{
    id: `0-${number}`,
    at,
    what: "changed",
    path: `list-${number}.txt`,
    where: "Files",
    size: 4,
    number,
    folder: "",
  },
  who: [{ session_id: id, heinzel: "Pip", helper: "", command: "c-1", name: "Tidy up" }],
  ...{ why, can_restore: true, restored: false, outside: false },
  ...more,
});
const call = (number: number, more: object = {}) => ({
  ...{ id: number, at, seconds: 2, tool: "run", title: "Run a command", about: `Step ${number}`, status: "completed" },
  ...{ commands: [], commands_failed: 0, helper: "", calls: [] },
  ...more,
});
const work = (more: object = {}) => ({
  ...{ id: "h-1", kind: "helper", name: "Find the ladder", state: "done", words: "Done.", started: at, ended: at },
  ...{ seconds: 75, background: true, why, model: "claude-haiku-5-5", effort: "low", cost_usd: 0.02, billing: "api" },
  ...more,
});

function lists(over: Record<string, unknown> = {}) {
  const asked = (request: Request) => new URL(request.url).searchParams;
  return mockApi({
    "/api/heinzel/done-files": (request: Request) =>
      asked(request).get("open")
        ? {
            able: true,
            opened: {
              ...{ id: "0-1", kind: "text", text: "milk\neggs", picture: "", whole: true, hidden: true },
              lines: [
                { sign: "-", text: "bread" },
                { sign: "+", text: "eggs" },
              ],
              ...{ kept_before: true, kept_after: true },
            },
          }
        : asked(request).get("before")
          ? { able: true, files: [file(9)], before: "" }
          : { able: true, files: [1, 2, 3, 4, 5, 6].map((number) => file(number)), before: "more" },
    "/api/heinzel/done-work": (request: Request) =>
      asked(request).get("open")
        ? {
            opened: {
              ...{ id: "h-1", line: "Look for the ladder", folder: "", text: "In the cellar", first: 1, whole: true },
              ...{ outside: false, hidden: false, files: [], steps: [call(7)] },
            },
          }
        : { works: [work()], running: [], before: "" },
    "/api/heinzel/done-calls": (request: Request) =>
      asked(request).get("open")
        ? {
            opened: {
              ...{ id: 1, copy_kept: "yes", went_in: [{ name: "Step 1", value: "seq 3" }], came_back: "1 2 3" },
              ...{ whole: true, hidden: false },
            },
          }
        : {
            answers: [{ why, calls: [call(1), call(2, { status: "failed" })] }],
            tools: [{ tool: "run", title: "Run a command", calls: 2 }],
            ...{ before: "", looked_to: null },
          },
    "/api/heinzel/space-restore": file(1),
    ...over,
  });
}

function show(more: Partial<Parameters<typeof Done>[0]> = {}) {
  const props = {
    ...{ sessionId: id, name: "Pip", newest: "", retired: false, leave: (go: () => void) => go },
    ...{ snapshot: { ...snapshot, name: "Pip", schedule: null }, summary: undefined, known: null },
    ...{ chatSeen: true, row: null, openRow: () => {} },
  };
  return render(
    <Providers client={queryClient()}>
      <MemoryRouter>
        <Done {...props} size="page" toAll={null} {...more} />
      </MemoryRouter>
    </Providers>,
  );
}
const block = (name: string) => screen.findByRole("region", { name });

it("opens a file to what changed, and brings back what it was", async () => {
  const { calls } = lists();
  show();
  const files = await block("Files");
  await userEvent.click(await within(files).findByRole("button", { name: /list-1\.txt/ }));
  expect(await within(files).findByRole("region", { name: "What changed" })).toHaveTextContent("Gone:bread");
  expect(within(files).getByText("By the command “Tidy up” · You asked: “Write my list”")).toBeVisible();
  expect(within(files).getByText("hz hides what looks like a key or a password.")).toBeVisible();
  await userEvent.click(within(files).getByRole("button", { name: "Undo this and any later changes: list-1.txt" }));
  await waitFor(() => expect(calls.some(({ method }) => method === "POST")).toBe(true));
  const press = calls.find(({ method }) => method === "POST");
  expect(await press?.json()).toEqual({ number: 1, session_id: id, folder: "" });
});

it("shows a file once, and opens it to all its changes, the newest open", async () => {
  const newest = file(3, { what: "removed", earlier: { made: 1, changed: 2, removed: 0, later: false } });
  const all = [file(3, { what: "removed" }), file(2), file(1, { what: "made", can_restore: false })];
  lists({
    "/api/heinzel/done-files": (request: Request) => {
      const { searchParams } = new URL(request.url);
      const opened = {
        ...{ id: "0-3", kind: "text", text: "milk", picture: "", whole: true, hidden: false, lines: [] },
      };
      if (searchParams.get("open")) return { able: true, opened: { ...opened, kept_before: true, kept_after: true } };
      return { able: true, files: searchParams.get("file") ? all : [newest], before: "" };
    },
  });
  show();
  const files = await block("Files");
  const row = await within(files).findByRole("button", { name: /list-3\.txt/ });
  expect(row).toHaveTextContent(/Deleted · .*, \d\d:\d\d · changed twice before$/);
  await userEvent.click(row);
  expect(await within(files).findByRole("region", { name: "What was in it" })).toHaveTextContent("milk");
  expect(within(files).getAllByRole("button", { expanded: false, name: /^(Made|Changed)/ })).toHaveLength(2);
  expect(within(files).getByRole("button", { name: "Bring back: list-3.txt" })).toBeVisible();
  const older = within(files).getAllByRole("button", { expanded: false, name: /^Changed/ })[0];
  if (older) await userEvent.click(older);
  expect(
    await within(files).findByRole("button", { name: "Undo this and all later changes: list-2.txt" }),
  ).toHaveTextContent("Undo this and all later changes");
});

it.each([
  [{ made: 1, changed: 1, removed: 0, later: false }, {}, `Changed twice · last today, ${timeOfDay(at)}`],
  [
    { made: 1, changed: 4, removed: 0, later: true },
    {},
    `Changed 5 times · last today, ${timeOfDay(at)} · it was changed again since`,
  ],
  [{ made: 1, changed: 0, removed: 0, later: false }, {}, `Changed · Today, ${timeOfDay(at)}`],
  [{ made: 1, changed: 0, removed: 1, later: false }, { what: "made" }, `Made again · Today, ${timeOfDay(at)}`],
  [
    { made: 1, changed: 1, removed: 0, later: true },
    { restored: true },
    `last today, ${timeOfDay(at)} · You undid the last change`,
  ],
])("tells what became of a file in one line: %o %o", async (earlier, more, said) => {
  vi.setSystemTime("2026-12-20T18:00:00Z");
  lists({ "/api/heinzel/done-files": { able: true, files: [file(1, { earlier, ...more })], before: "" } });
  show();
  expect(await within(await block("Files")).findByRole("button", { name: /list-1\.txt/ })).toHaveTextContent(said);
  vi.useRealTimers();
});

it.each([
  [
    "You asked: “Write my list”",
    { who: [{ session_id: id, heinzel: "Pip", helper: "", command: "", name: "changed “a”" }] },
  ],
  [
    "By the sub-Heinzel “Sort it”",
    { who: [{ session_id: id, heinzel: "Pip", helper: "Sort it", command: "c", name: "x" }] },
  ],
  ["By the job “Tidy”", { why: { ...why, by: "job", job: "Tidy" } }],
])("says once whose work a change was: %s", async (said, more) => {
  const one = file(1, { earlier: { made: 0, changed: 0, removed: 0, later: false }, ...more });
  lists({
    "/api/heinzel/done-files": (request: Request) =>
      new URL(request.url).searchParams.get("open")
        ? { able: true, opened: { id: "0-1", kind: "other", kept_before: true, kept_after: true } }
        : { able: true, files: [one], before: "" },
  });
  show();
  const files = await block("Files");
  await userEvent.click(await within(files).findByRole("button", { name: /list-1\.txt/ }));
  expect(within(files).getByText(said)).toBeVisible();
  expect(within(files).getByRole("button", { name: "Undo this change: list-1.txt" })).toBeVisible();
});

it("begins with the latest few, and unfolds all of it in place, with its search and in pieces", async () => {
  lists();
  const toAll = vi.fn();
  show({ size: "beside", toAll });
  const files = await block("Files");
  expect(await within(files).findAllByText(/list-/)).toHaveLength(5);
  expect(within(files).getByRole("searchbox")).toBeVisible();
  await userEvent.click(within(files).getByRole("button", { name: "All of it" }));
  await waitFor(() => expect(within(files).getAllByText(/list-/)).toHaveLength(6));
  await userEvent.click(within(files).getByRole("button", { name: "Show older" }));
  expect(await within(files).findByText("list-9.txt")).toBeVisible();
  expect(toAll, "a list needs no large view").not.toHaveBeenCalled();
});

it("says that hz can't tell who it was, and changes nothing of a retired Heinzel", async () => {
  const two = ["Tidy up", "Sort"].map((name) => ({ session_id: id, heinzel: "Pip", helper: "", command: "c", name }));
  const only = file(1, { who: two, why: null });
  lists({ "/api/heinzel/done-files": { able: true, files: [only], before: "" } });
  show({ retired: true });
  const files = await block("Files");
  await userEvent.click(await within(files).findByRole("button", { name: /list-1\.txt/ }));
  expect(
    within(files).getByText("hz can’t tell who it was. At work then: Pip with “Tidy up”, Pip with “Sort”"),
  ).toBeVisible();
  expect(within(files).queryByRole("button", { name: /Undo|Bring back/ })).toBeNull();
});

it("tells how a sub-Heinzel ended, what it cost and what it did", async () => {
  lists();
  show();
  const works = await block("Ended tasks and sub-Heinzels");
  const row = await within(works).findByRole("button", { name: /Find the ladder/ });
  expect(row).toHaveTextContent("Sub-Heinzel · Done after 1 minute");
  expect(row).toHaveTextContent("2 cents");
  await userEvent.click(row);
  expect(await within(works).findByRole("region", { name: "Its answer" })).toHaveTextContent("In the cellar");
  expect(within(works).getByText(/claude-haiku-5-5, effort low/)).toBeVisible();
  expect(within(works).getByRole("button", { name: /Step 7/ })).toBeVisible();
});

it("shows what went into a call and what came back, and asks for what failed", async () => {
  const { calls } = lists();
  show();
  const block3 = await block("Tool calls");
  expect(await within(block3).findByText("For “Write my list”")).toBeVisible();
  await userEvent.click(within(block3).getByRole("button", { name: /Step 1/ }));
  expect(await within(block3).findByRole("region", { name: "What went in" })).toHaveTextContent("seq 3");
  expect(within(block3).getByRole("region", { name: "What came back" })).toHaveTextContent("1 2 3");
  await userEvent.click(within(block3).getByRole("switch", { name: "Only what failed" }));
  await userEvent.selectOptions(within(block3).getByRole("combobox", { name: "Tool" }), "run");
  await waitFor(() =>
    expect(calls.map(({ url }) => new URL(url).searchParams)).toSatisfy((all: URLSearchParams[]) =>
      all.some((each) => each.get("failed") === "true" && each.get("tool") === "run"),
    ),
  );
});

it("says of a call that changed nothing whether it was so already, can't be done or was refused", async () => {
  const ended = (status: string, number: number) => call(number, { title: "Change a Heinzel", about: "", status });
  lists({
    "/api/heinzel/done-calls": {
      answers: [{ why, calls: [ended("unchanged", 1), ended("impossible", 2), ended("denied", 3)] }],
      ...{ tools: [], before: "", looked_to: null },
    },
  });
  show();
  const calls = await block("Tool calls");
  const rows = await within(calls).findAllByRole("button", { name: /Change a Heinzel/ });
  expect(rows.map((row) => /Nothing to change|Not possible|Not done/.exec(row.textContent ?? "")?.[0])).toEqual([
    "Nothing to change",
    "Not possible",
    "Not done",
  ]);
});

it("says in one sentence that there is nothing yet, and nothing at all of an older hz", async () => {
  lists({
    "/api/heinzel/done-files": { able: true, files: [], before: "" },
    "/api/heinzel/done-work": { status: 404, body: { error: "Not Found" } },
    "/api/heinzel/done-calls": { answers: [], tools: [], before: "", looked_to: null },
  });
  show();
  expect(await screen.findByText(/^Pip hasn’t made or changed a file yet/)).toBeVisible();
  expect(await screen.findByText("Pip hasn’t used a tool yet.")).toBeVisible();
  expect(screen.queryByText("Ended tasks and sub-Heinzels")).toBeNull();
});

it("keeps the numbers for programmers closed until somebody asks", async () => {
  lists();
  show();
  const more = await screen.findByRole("button", { name: "For programmers" });
  expect(more).toHaveAttribute("aria-expanded", "false");
  await userEvent.click(more);
  expect(await block("For programmers")).toBeVisible();
});
