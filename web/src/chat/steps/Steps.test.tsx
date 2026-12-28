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
    ...{ status: "completed", by_you: false, said: "", helper: "", calls: [] },
    ...{ commands: [], went: [], commands_failed: 0, not_begun: 0 },
    ...more,
  }) as SchemaDoneCall;
const piece = (first: number, last: number, more: object = {}) => ({
  ...{ said: "", steps: [{ kind: "page" as const, count: last - first + 1 }], failed: 0, stopped: 0 },
  ...{ running: 0, first, last },
  ...more,
});
const did = (more: Partial<SchemaAnswerDid> = {}): SchemaAnswerDid => ({
  turn,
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
  began = null as string | null,
} = {}) {
  const now = { calls, running };
  const asked = mockApi({
    "/api/heinzel/done-calls": (request: Request) => {
      const query = new URL(request.url).searchParams;
      if (!query.get("open")) {
        return { answers: [{ why: { turn, by: "person", at: later(0) }, calls: now.calls, began }] };
      }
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

  it("tells how long it thought before its first step", async () => {
    hz({ calls: [call(9), call(11)], began: later(0) });
    finished(did({ pieces: [piece(9, 11, { steps: [{ kind: "page", count: 2 }] })] }));
    await userEvent.setup().click(group("2 pages read"));
    expect((await screen.findAllByRole("listitem"))[0]).toHaveTextContent(/^Thought for 9 seconds$/);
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
    expect(screen.getByRole("button", { name: /Run a command/ })).toHaveTextContent(/: page 1Not done · \d/);
    expect(await screen.findByText("It printed nothing.")).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "What came back" })).toHaveTextContent("Ended with 2");
  });
});

describe("how a step ended", () => {
  const run = (more: object) => call(1, { tool: "run", title: "Run a command", commands: ["c-1"], ...more });
  const went = (id: string, more: object = {}) => ({
    id,
    state: "done",
    how: "ended",
    code: 0,
    by_you: false,
    ...more,
  });
  const row = async (its: SchemaDoneCall, language: "English" | "German" = "English") => {
    hz({ calls: [its] });
    const { container } = finished(did({ language, pieces: [piece(1, 1)] }));
    await userEvent.setup().click(group(/1 (page read|Seite gelesen)/));
    const button = await screen.findByRole("button", { name: /page 1/ });
    return { button, container, sign: button.querySelector("svg")?.getAttribute("class") ?? "" };
  };

  it.each([
    [{}, "Worked", "Hat geklappt", "lucide-check"],
    [{ status: "failed", commands_failed: 1 }, "Did not work", "Hat nicht geklappt", "lucide-x"],
    [{ status: "stopped", by_you: true }, "Stopped by you", "Von dir gestoppt", "lucide-circle-stop"],
    [{ status: "stopped" }, "Stopped", "Gestoppt", "lucide-circle-stop"],
    [{ status: "running", seconds: null }, "Still at it", "Läuft noch", "lucide-loader"],
    [
      { status: "failed", commands: ["c-1", "c-2", "c-3"], commands_failed: 1 },
      "1 of 3 commands did not work",
      "1 von 3 Befehlen hat nicht geklappt",
      "lucide-x",
    ],
    [
      { status: "failed", commands: ["c-1", "c-2"], commands_failed: 2, not_begun: 1 },
      "2 of 3 commands did not work",
      "2 von 3 Befehlen haben nicht geklappt",
      "lucide-x",
    ],
    [
      { status: "running", seconds: null, commands: ["c-1", "c-2"], commands_failed: 1 },
      "Still at it · 1 of 2 commands did not work",
      "Läuft noch · 1 von 2 Befehlen hat nicht geklappt",
      "lucide-loader",
    ],
  ])("says it in words and with a sign (%o)", async (more, english, german, sign) => {
    const first = await row(run(more));
    expect(first.button.textContent).toContain(`page 1${english} · `);
    expect(first.sign).toContain(sign);
    cleanup();
    turn += "g"; // what is open is kept for each answer
    expect((await row(run(more), "German")).button.textContent).toContain(`page 1${german} · `);
  });

  it("says in the line of a group how many were stopped", () => {
    hz();
    finished(did({ pieces: [piece(1, 3, { failed: 1, stopped: 2 })] }));
    expect(group("3 pages read, 1 step did not work, 2 steps stopped")).toBeInTheDocument();
  });

  it("tells beside each command of several how it ended, the first one first, and nothing twice", async () => {
    const all = {
      ...{ status: "failed", commands: ["c-1", "c-2", "c-3"], commands_failed: 1 },
      went: [
        went("c-1"),
        went("c-2", { state: "failed", code: 3 }),
        went("c-3", { state: "stopped", how: "stopped", by_you: true }),
      ],
    };
    hz({ calls: [run(all)], opened: { came_back: "All of it once more" } });
    const { container } = finished(did({ pieces: [piece(1, 1)] }));
    const user = userEvent.setup();
    await user.click(group("1 page read"));
    await user.click(await screen.findByRole("button", { name: /page 1/ }));
    await waitFor(() => expect(screen.getAllByText("Compare prices")).toHaveLength(3));
    expect(screen.getAllByText("Compare prices").map((name) => name.parentElement?.textContent)).toEqual([
      "Compare prices · Worked",
      "Compare prices · Did not work (exit code 3)",
      "Compare prices · Stopped by you",
    ]);
    expect(container).not.toHaveTextContent("All of it once more");
  });

  it("still says why one of them never began", async () => {
    const some = { status: "failed", commands_failed: 1, not_begun: 1, went: [went("c-1")] };
    hz({ calls: [run(some)], opened: { came_back: "There is no such folder" } });
    finished(did({ pieces: [piece(1, 1)] }));
    const user = userEvent.setup();
    await user.click(group("1 page read"));
    await user.click(await screen.findByRole("button", { name: /page 1/ }));
    expect(await screen.findByRole("region", { name: "What came back" })).toHaveTextContent("no such folder");
  });

  it("follows a sub-Heinzel that goes on beside the answer to what it found", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const sent = { tool: "hz:helper", title: "Ask a sub-Heinzel", helper: "h-1" };
    let opened: object = { came_back: "", coming: true };
    const { now } = hz({ calls: [call(1, { ...sent, status: "running", seconds: null })], opened: () => opened });
    finished(did({ pieces: [piece(1, 1)] })); // the answer is there already
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(group("1 page read"));
    await user.click(await screen.findByRole("button", { name: /Still at it/ }));
    expect(await screen.findByText("Not back yet.")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "What the sub-Heinzel found" })).toBeNull();
    opened = { came_back: "The larch is green.", coming: false };
    now.calls = [call(1, { ...sent, seconds: 90 })];
    await act(async () => void (await vi.advanceTimersByTimeAsync(4200)));
    expect(screen.getByRole("button", { name: /Ask a sub-Heinzel/ })).toHaveTextContent(/Worked · .* · 1 min 30 s/);
    expect(screen.getByRole("region", { name: "What the sub-Heinzel found" })).toHaveTextContent("The larch is green.");
  });

  it("does not call the reason of one that failed something it found", async () => {
    const sent = { tool: "hz:helper", title: "Ask a sub-Heinzel", helper: "h-1", status: "failed" };
    hz({ calls: [call(1, sent)], opened: (all) => (all ? {} : { came_back: "", ended: "Its AI gave no answer." }) });
    finished(did({ pieces: [piece(1, 1)] }));
    const user = userEvent.setup();
    await user.click(group("1 page read"));
    await user.click(await screen.findByRole("button", { name: /Ask a sub-Heinzel/ }));
    expect(await screen.findByText("Its AI gave no answer.")).toBeInTheDocument();
    expect(screen.queryByText("What the sub-Heinzel found")).toBeNull();
  });

  it("says where hz has no copy of what came back, instead of that nothing did", async () => {
    hz({ calls: [call(1)], opened: { came_back: "", back_kept: false } });
    finished(did({ pieces: [piece(1, 1)] }));
    const user = userEvent.setup();
    await user.click(group("1 page read"));
    await user.click(await screen.findByRole("button", { name: /page 1/ }));
    expect(await screen.findByText("hz has no copy of what came back.")).toBeInTheDocument();
    expect(screen.queryByText("Nothing came back.")).toBeNull();
  });
});

describe("while it is worked on", () => {
  it("asks again for what a finished step brought until hz has kept it, and shows it by itself", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let opened: object = { came_back: "", coming: true };
    hz({ calls: [call(1), call(2, { status: "running", seconds: null })], opened: () => opened });
    const one = did({ pieces: [piece(1, 2, { running: 1 })] });
    draw(<StepsSoFar sessionId={pip} work={work({ did: one })} text={null} onGrown={() => {}} />);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(group("2 pages read, 1 step still running"));
    await user.click(await screen.findByRole("button", { name: /page 1/ }));
    expect(await screen.findByText("Not back yet.")).toBeInTheDocument();
    expect(screen.queryByText("Nothing came back.")).toBeNull();
    opened = { came_back: "The first page", coming: false };
    await act(async () => void (await vi.advanceTimersByTimeAsync(2100)));
    expect(screen.getByRole("region", { name: "What came back" })).toHaveTextContent("The first page");
  });

  it("says that nothing is back of a step that runs, and grows by the next one", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { now } = hz({
      calls: [call(1, { status: "running", seconds: null })],
      opened: { copy_kept: "no", went_in: [], came_back: "", coming: true },
    });
    const one = did({
      pieces: [piece(1, 1, { running: 1 })],
      now: { kind: "page", title: "", where: "a.example", count: 1 },
    });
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
      line(work({ did: did({ now: { kind: "command", title: "Run a command", where: "", count: 1 } }) })),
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
    [{ kind: "page", title: "Read a page", where: "a.example", count: 1 }, "reads a.example", "liest a.example"],
    [{ kind: "search", title: "Search the web", where: "", count: 1 }, "searches the web", "sucht im Web"],
    [{ kind: "command", title: "Run a command", where: "", count: 1 }, "runs a command", "führt einen Befehl aus"],
    [{ kind: "helper", title: "", where: "", count: 1 }, "waits for a sub-Heinzel", "wartet auf einen Unter-Heinzel"],
    [{ kind: "helper", title: "", where: "", count: 2 }, "waits for 2 sub-Heinzels", "wartet auf 2 Unter-Heinzel"],
    [{ kind: "tool", title: "Look at the desk", where: "", count: 1 }, "Look at the desk", "Look at the desk"],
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
    const now = { kind: "search", title: "Search the web", where: "", count: 1 } as const;
    draw(line(work({ title: "", did: did({ now }) })));
    expect(doing()).toHaveTextContent(/thinks …$/);
  });

  it("goes on with the others when one of several steps is over, as the group above it says", () => {
    hz();
    const now = { kind: "search", title: "Search the web", where: "", count: 1 } as const;
    const over = Date.now();
    const at = (running: number, asked: number) =>
      line(work({ title: "", over, asked, did: did({ now, pieces: [piece(1, 3, { running })] }) }));
    const view = draw(at(2, over - 50)); // read before the stream said so
    expect(doing()).toHaveTextContent(/searches the web$/);
    view.rerender(at(1, over + 200)); // and after it: this one still runs
    expect(doing()).toHaveTextContent(/searches the web$/);
    view.rerender(at(1, over - 50));
    expect(doing()).toHaveTextContent(/thinks …$/);
  });

  it("moves a little while it works, not for a person who wants less motion, and brings into view what it opens", async () => {
    hz({ running: [at({})] });
    const { container } = draw(<div data-conversation="">{line(work({ did: did({ now: null }) }))}</div>);
    const sign = doing().querySelector("[aria-hidden].rounded-full");
    expect(sign?.className).toContain("motion-safe:animate-pulse");
    expect(sign?.className).not.toMatch(/(^| )animate-/);
    const talk = container.querySelector("[data-conversation]") as HTMLElement;
    talk.getBoundingClientRect = () => new DOMRect(0, 0, 390, 500);
    doing().getBoundingClientRect = () => new DOMRect(0, 470, 390, 200);
    await userEvent.setup().click(await within(doing()).findByRole("button"));
    expect(talk.scrollTop).toBe(182); // all of it, and the room under it
  });
});

it("counts the pause from when the answer went on, not from the end of what went on beside it", () => {
  const beside = call(1, { seconds: 90, waited: 1 });
  expect([...pauses([beside, call(12), call(20, { seconds: null, waited: 2 }), call(30)])]).toEqual([
    [12, 10],
    [20, 7],
    [30, 8],
  ]);
});

it("counts the time before the first step too, from when hz began with the answer", () => {
  expect([...pauses([call(9), call(20)], later(0))]).toEqual([
    [9, 9],
    [20, 10],
  ]);
});

it("counts no pause after a step whose end nobody knows", () => {
  const some = [call(1), call(5), call(20, { seconds: null, status: "dropped" }), call(90), call(95)];
  expect([...pauses(some)]).toEqual([
    [5, 3],
    [20, 14],
    [95, 4],
  ]);
});
