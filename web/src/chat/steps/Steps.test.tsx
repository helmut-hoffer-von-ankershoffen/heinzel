// What a Heinzel did for an answer, in the answer: words and groups in their order, each step one press away, the same
// while it runs and afterwards, in the language of the person. Everything in here is made up.
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SchemaAnswerDid, SchemaDoneCall } from "@/api/schema";
import { Providers, queryClient } from "@/app/providers";
import { type Work, WorkingLine } from "@/chat/WorkingLine";
import { timeOfDay } from "@/lib/dayTime";
import { expectAccessible, mockApi } from "@/test/render";
import { pauses } from "./Group";
import { StepsOf, StepsSoFar } from "./Steps";

let pip = "";
let turn = "";
let tests = 0;
const from = Date.parse("2026-12-20T09:12:00Z");
const later = (seconds: number) => new Date(from + seconds * 1000).toISOString();

const call = (id: number, more: object = {}) =>
  ({
    ...{ id, at: later(id), seconds: 1, tool: "web:fetch", title: "Read a page", about: `page ${id}` },
    ...{ status: "completed", said: "", commands: [], commands_failed: 0, helper: "", calls: [] },
    ...more,
  }) as SchemaDoneCall;
const piece = (first: number, last: number, more: object = {}) => ({
  ...{ said: "", steps: [{ kind: "page" as const, count: last - first + 1 }], failed: 0, running: 0, first, last },
  ...more,
});
const did = (more: Partial<SchemaAnswerDid> = {}): SchemaAnswerDid => ({
  language: "English",
  pieces: [
    piece(1, 2, { said: "I look at the **timetable** first.", steps: [{ kind: "page", count: 2 }] }),
    piece(9, 9, { said: "Now the prices.", steps: [{ kind: "command", count: 1 }], failed: 1 }),
  ],
  now: null,
  ...more,
});
const work = (more: Partial<Work> = {}): Work => ({
  ...{ requestId: "cli-1", turn, step: 3, title: "Run a command", began: Date.now(), did: did(), asked: Date.now() },
  ...more,
});

/** hz as these answers need it: the calls of the answer, one call opened, one command opened, and what runs. */
function hz({
  calls = [call(1), call(2), call(9, { title: "Run a command", tool: "run", status: "failed" })] as SchemaDoneCall[],
  opened = {} as object | ((all: boolean) => object),
  command = () => ({}) as object,
  running = [] as object[],
} = {}) {
  const now = { calls, running };
  const asked = mockApi({
    "/api/heinzel/done-calls": (request: Request) => {
      const query = new URL(request.url).searchParams;
      if (!query.get("open")) return { answers: [{ why: { turn, by: "person", at: later(0) }, calls: now.calls }] };
      const more = typeof opened === "function" ? opened(query.get("all") === "true") : opened;
      const base = { copy_kept: "yes", went_in: [{ name: "url", value: "https://a.example" }], came_back: "A page" };
      return {
        opened: { id: Number(query.get("open")), ...base, whole: true, hidden: false, outside: false, ...more },
      };
    },
    "/api/heinzel/done-work": (request: Request) => ({
      opened: {
        ...{ id: new URL(request.url).searchParams.get("open"), name: "Compare prices", running: false, folder: "" },
        ...{ line: "sort prices.csv", text: "12.50", first: 1, whole: true, outside: false, hidden: false },
        ...{ files: [], steps: [], ...command() },
      },
    }),
    "/api/heinzel/commands": () => ({ able: true, running: now.running, ended: [] }),
    "/api/heinzel/command-stop": () => ({ able: true, running: [], ended: [] }),
  });
  return { ...asked, now };
}
const at = (more: object) => ({
  ...{ kind: "command", id: "c-1", session_id: pip, heinzel: "Pip", name: "Compare prices", state: "running" },
  ...{ background: false, started: later(0), until: later(600), ended: null, words: "", last: "row 12", ...more },
});

function draw(children: ReactNode) {
  const client = queryClient();
  return render(children, { wrapper: ({ children: all }) => <Providers client={client}>{all}</Providers> });
}
const finished = (its: SchemaAnswerDid) => draw(<StepsOf sessionId={pip} message={{ turn_id: turn, did: its }} />);
const group = (name: string | RegExp) => screen.getByRole("button", { name });

beforeEach(() => {
  tests += 1; // what is open is kept for each step of each Heinzel
  pip = `hz-01ARZ3NDEKTSV4RRFFQ69G5${String(tests).padStart(3, "0")}`;
  turn = `interactive-${String(tests).padStart(64, "0")}`;
});
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.useRealTimers();
});

describe("an answer that is there", () => {
  it("has its words and folded groups in the order in which they came", async () => {
    const { calls } = hz();
    const { container } = finished(did());
    const said = container.textContent ?? "";
    const places = ["timetable", "2 pages read", "Now the prices.", "1 command run, 1 step did not work"].map((each) =>
      said.indexOf(each),
    );
    expect(places).not.toContain(-1);
    expect(places).toEqual([...places].sort((one, other) => one - other));
    expect(container.querySelector("strong")).toHaveTextContent("timetable"); // words look as an answer does
    expect(group("2 pages read")).toHaveAttribute("aria-expanded", "false");
    expect(calls).toHaveLength(0); // folded, nothing of it is read
    await expectAccessible(container);
  });

  it("opens a group where it stands: each step, and how long it thought between two of them", async () => {
    hz({ calls: [call(1), call(2, { at: later(16) }), call(9)] });
    const { container } = finished(did());
    await userEvent.setup().click(group("2 pages read"));
    const rows = await screen.findAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual([
      `Read a page: page 1Worked · ${timeOfDay(later(1))} · 1 second`,
      "Thought for 14 seconds",
      `Read a page: page 2Worked · ${timeOfDay(later(16))} · 1 second`,
    ]);
    expect(group("2 pages read")).toHaveAttribute("aria-expanded", "true");
    await expectAccessible(container);
  });

  it("speaks German to a person who wrote German", async () => {
    hz({ opened: { came_back: "", outside: false } });
    finished(did({ language: "German" }));
    const user = userEvent.setup();
    await user.click(group("2 Seiten gelesen"));
    expect(group("1 Befehl ausgeführt, 1 Schritt hat nicht geklappt")).toBeInTheDocument();
    const [row] = await screen.findAllByRole("button", { name: /Hat geklappt/ });
    await user.click(row as HTMLElement);
    expect(await screen.findByRole("region", { name: "Was hineinging" })).toHaveTextContent("https://a.example");
    expect(screen.getByText("Es kam nichts zurück.")).toBeInTheDocument();
  });

  it("shows words of an older answer inside the group, for they were never shown before", async () => {
    hz({ calls: [call(1, { said: "First the timetable." }), call(2)] });
    const { container } = finished(did({ pieces: [piece(1, 2)] }));
    expect(container).not.toHaveTextContent("First the timetable.");
    await userEvent.setup().click(group("2 pages read"));
    expect(await screen.findByText("First the timetable.")).toBeInTheDocument();
  });

  it("says nothing where nothing was done", () => {
    hz();
    expect(finished(did({ pieces: [] })).container).toBeEmptyDOMElement();
    expect(draw(<StepsOf sessionId={pip} message={{ turn_id: turn, did: null }} />).container).toBeEmptyDOMElement();
  });

  it("opens a group of hundreds of steps at once", async () => {
    hz({ calls: Array.from({ length: 400 }, (_, number) => call(number + 1)) });
    finished(did({ pieces: [piece(1, 400)] }));
    await userEvent.setup().click(group("400 pages read"));
    expect(await screen.findAllByRole("listitem")).toHaveLength(400);
  });
});

describe("a step that is opened", () => {
  const open = async (calls: SchemaDoneCall[], opened: object | ((all: boolean) => object), more: object = {}) => {
    const made = hz({ calls, opened, ...more });
    finished(did({ pieces: [piece(1, 1)] }));
    const user = userEvent.setup();
    await user.click(group("1 page read"));
    await user.click(await screen.findByRole("button", { name: new RegExp(calls[0]?.title ?? "") }));
    return { ...made, user };
  };

  it("names words of a stranger, and shows all of a long text only when it is asked to", async () => {
    const { user, calls } = await open([call(1)], (all) => ({
      came_back: all ? "the beginning and the end" : "the beginning",
      whole: all,
      outside: true,
    }));
    expect(await screen.findByText("This may hold words of strangers.")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "What came back" })).toHaveTextContent(/^the beginning$/);
    await user.click(screen.getByRole("button", { name: "Show all of it" }));
    await waitFor(() =>
      expect(screen.getByRole("region", { name: "What came back" })).toHaveTextContent("the beginning and the end"),
    );
    expect(screen.queryByRole("button", { name: "Show all of it" })).toBeNull();
    expect(calls.map(({ url }) => new URL(url).searchParams.get("all"))).toEqual([null, null, "true"]);
  });

  it("still says after a web search what was searched for, by whom and how much there was", async () => {
    await open([call(1, { tool: "web:search", title: "Search the web" })], {
      copy_kept: "search",
      went_in: [],
      came_back: "",
      searched: { words: "hotels in Lisbon", goes_to: "Example Search", found: 6, why: "" },
    });
    expect(await screen.findByText("Searched for “hotels in Lisbon” with Example Search; 6 results.")).toBeVisible();
    expect(screen.getByText(/hz keeps no words from an answer that searched the web/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "What came back" })).toBeNull();
  });

  it("says of a question that its card stands below", async () => {
    await open([call(1, { status: "proposed", title: "Ask you" })], { came_back: "It asked." });
    expect(await screen.findByText("Its card stands below in this chat.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Ask you/ })).toHaveTextContent("Asked for your yes");
  });

  it("shows what a command prints while it prints it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let lines = "";
    const running = { status: "running", seconds: null, tool: "run", title: "Run a command", commands: ["c-1"] };
    await open([call(1, running)], { coming: true }, { command: () => ({ running: true, text: lines }) });
    expect(await screen.findByRole("region", { name: "The command" })).toHaveTextContent("sort prices.csv");
    expect(screen.getByText("It has printed nothing yet.")).toBeInTheDocument();
    lines = "row 1\nrow 2";
    await act(async () => void (await vi.advanceTimersByTimeAsync(2100)));
    expect(screen.getByRole("region", { name: "What it printed" })).toHaveTextContent("row 1 row 2");
    lines = "row 1\nrow 2\nrow 3";
    await act(async () => void (await vi.advanceTimersByTimeAsync(2100)));
    expect(screen.getByRole("region", { name: "What it printed" })).toHaveTextContent("row 1 row 2 row 3");
  });

  it("tells beside a command that did not work why, and that it was not done is no “Not allowed”", async () => {
    const failed = { tool: "run", title: "Run a command", commands: ["c-1"], commands_failed: 1, status: "denied" };
    await open([call(1, failed)], { came_back: "Ended with 2" }, { command: () => ({ text: "" }) });
    expect(screen.getByRole("button", { name: /Run a command/ })).toHaveTextContent(
      /Not done · 1 command did not work/,
    );
    expect(await screen.findByText("It printed nothing.")).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "What came back" })).toHaveTextContent("Ended with 2");
  });
});

describe("while it is worked on", () => {
  it("says that nothing is back of a step that runs, and grows by the next one", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { now } = hz({
      calls: [call(1, { status: "running", seconds: null })],
      opened: { copy_kept: "no", went_in: [], came_back: "", coming: true },
    });
    const one = did({ pieces: [piece(1, 1, { running: 1 })], now: { kind: "page", title: "", where: "a.example" } });
    draw(<StepsSoFar sessionId={pip} work={work({ did: one })} text={null} onGrown={() => {}} />);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(group("1 page read, 1 step still running"));
    await user.click(await screen.findByRole("button", { name: /Still at it/ }));
    expect(await screen.findByText("Not back yet.")).toBeInTheDocument();
    expect(screen.queryByText(/hz has no copy/)).toBeNull();
    now.calls = [call(1), call(2, { status: "running", seconds: null })];
    await act(async () => void (await vi.advanceTimersByTimeAsync(2100)));
    expect(screen.getAllByRole("button", { name: /page \d/ })).toHaveLength(1); // the group says how far it goes
  });

  it("asks hz at once when the stream says that a step begins, in the window that waits for it", async () => {
    sessionStorage.setItem("hz.token", "test-token");
    let known = did({ pieces: [] });
    const { calls } = mockApi({
      "/api/heinzel/chat-turn-state": (request: Request) => ({
        ...{ session_id: pip, request_id: new URL(request.url).searchParams.get("request_id"), turn_id: turn },
        ...{ status: "unresolved", running: true, did: known },
      }),
    });
    const its = work({ did: undefined, step: 0, title: "" });
    const at = (step: number, title: string) => (
      <StepsSoFar sessionId={pip} work={{ ...its, step, title }} text={null} onGrown={() => {}} />
    );
    const view = draw(at(0, ""));
    await waitFor(() => expect(calls).toHaveLength(1));
    known = did({ pieces: [piece(1, 1, { said: "First the timetable.", running: 1 })] });
    view.rerender(at(1, "Read a page"));
    expect(await screen.findByText("First the timetable.", {}, { timeout: 900 })).toBeInTheDocument();
    expect(calls).toHaveLength(2);
    expect(screen.getByText("First the timetable.").closest("[aria-live=polite]")).not.toBeNull();
    expect(group(/1 page read/).closest("[aria-live=off]")).not.toBeNull();
  });

  it("keeps words that turn out to be no answer until they stand among the steps", async () => {
    const before = work({ did: did({ pieces: [] }), asked: Date.now() - 1000 });
    const at = (its: Work, text: string | null) => (
      <StepsSoFar sessionId={pip} work={its} text={text} onGrown={() => {}} />
    );
    const view = draw(at(before, "First the timetable."));
    expect(screen.queryByText("First the timetable.")).toBeNull(); // the answer that is written shows it
    view.rerender(at(before, null));
    expect(screen.getByText("First the timetable.")).toBeInTheDocument();
    const now = did({ pieces: [piece(1, 1, { said: "First the timetable." })] });
    view.rerender(at({ ...before, did: now, asked: Date.now() + 50 }, null));
    expect(screen.getAllByText("First the timetable.")).toHaveLength(1);
  });

  it("leaves a group open, and the keyboard on it, when the answer comes", async () => {
    hz();
    const view = draw(<StepsSoFar sessionId={pip} work={work()} text={null} onGrown={() => {}} />);
    const user = userEvent.setup();
    await user.click(group("2 pages read"));
    expect(await screen.findAllByRole("button", { name: /^Read a page/ })).toHaveLength(2);
    const before = group("2 pages read");
    view.rerender(
      <article>
        <StepsOf sessionId={pip} message={{ turn_id: turn, did: did() }} />
      </article>,
    );
    expect(group("2 pages read")).not.toBe(before);
    expect(group("2 pages read")).toHaveAttribute("aria-expanded", "true");
    expect(group("2 pages read")).toHaveFocus();
    expect(screen.getAllByRole("button", { name: /^Read a page/ })).toHaveLength(2);
    expect(group(/1 command run/)).toHaveAttribute("aria-expanded", "false");
  });
});

describe("the line of now", () => {
  const line = (its: Work) => <WorkingLine sessionId={pip} name="Pip" work={its} stopping={false} />;
  const doing = () => document.querySelector("[data-working-line]") as HTMLElement;

  it("names the command the answer waits for, counts what runs beside it, and opens to all of it", async () => {
    const beside = [
      at({ id: "c-2", name: "Count the words", background: true }),
      at({ id: "h-1", kind: "helper", name: "Find a ladder", background: true }),
    ];
    hz({ running: [...beside, at({})] });
    const { container } = draw(
      line(work({ did: did({ now: { kind: "command", title: "Run a command", where: "" } }) })),
    );
    await waitFor(() => expect(doing()).toHaveTextContent(/0:0\d · runs “Compare prices” · 2 running tasks$/));
    const press = within(doing()).getByRole("button");
    await userEvent.setup().click(press);
    expect(press).toHaveAttribute("aria-expanded", "true");
    const rows = within(doing()).getAllByRole("listitem");
    expect(rows.map((row) => row.querySelector(".text-sm")?.textContent)).toEqual([
      "Compare prices",
      "Count the words",
      "Find a ladder",
    ]);
    expect(within(doing()).getByRole("button", { name: "Stop: Compare prices" })).toBeEnabled();
    await expectAccessible(container);
  });

  it.each([
    [{ kind: "page", title: "Read a page", where: "a.example" }, "reads a.example", "liest a.example"],
    [{ kind: "search", title: "Search the web", where: "" }, "searches the web", "sucht im Web"],
    [{ kind: "command", title: "Run a command", where: "" }, "runs a command", "führt einen Befehl aus"],
    [{ kind: "tool", title: "Look at the desk", where: "" }, "Look at the desk", "Look at the desk"],
    [null, "thinks …", "denkt nach …"],
  ] as const)("says what goes on, in both languages (%o)", async (now, english, german) => {
    hz();
    const view = draw(line(work({ did: did({ now }) })));
    expect(doing()).toHaveTextContent(new RegExp(`0:0\\d · ${english}$`));
    expect(within(doing()).queryByRole("button")).toBeNull(); // nothing runs that one could stop
    view.rerender(line(work({ did: did({ now, language: "German" }) })));
    expect(doing()).toHaveTextContent(new RegExp(`0:0\\d · ${german}$`));
  });

  it("does not go on naming a step that the stream says is over", () => {
    hz();
    const now = { kind: "search", title: "Search the web", where: "" } as const;
    draw(line(work({ title: "", did: did({ now }) })));
    expect(doing()).toHaveTextContent(/thinks …$/);
  });
});

it("counts no pause after a step whose end nobody knows", () => {
  const some = [call(1), call(5), call(20, { seconds: null, status: "dropped" }), call(90), call(95)];
  expect([...pauses(some)]).toEqual([
    [5, 3],
    [20, 14],
    [95, 4],
  ]);
});
