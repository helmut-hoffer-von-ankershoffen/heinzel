// The lines below: each says how it is now in words nobody has to look up, and opens to change it.
import { act, cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Customize from "@/chat/inside/customize/Customize";
import { renderPage, sessionId, snapshot } from "@/test/heinzelPage";
import { heinzelJobs, job, reads, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { HistoryLine, Lines } from "./Lines";

const access = {
  selected: "claude-code",
  options: [
    { name: "claude-code", title: "Claude Code", heinzels: true, status: "ready", models: [] },
    { name: "larch", title: "Larch plan", heinzels: true, status: "ready", models: [] },
  ],
};
const level = {
  session_id: sessionId,
  profile_revision: 1,
  level: "auto",
  provider: null,
  model: null,
  problem: null,
  limit: null,
  runs_as: null,
};

function shown(
  more: {
    billing?: string | null;
    provider?: string | null;
    may?: ReturnType<typeof reads>;
    jobs?: string[];
    changes?: object[];
    folders?: object[];
    alerts?: string[];
    /** Each skill by its title, and whether it is off for this Heinzel. */
    skills?: Record<string, boolean>;
    always?: string[];
    hours?: { kind: string; until: string }[];
    /** The line that an address names. */
    row?: string;
    /** Every way out of the view goes through it. */
    leave?: (go: () => void) => () => void;
  } = {},
) {
  const jobs = heinzelJobs({
    session_id: sessionId,
    jobs: (more.jobs ?? []).map((title) => view({ job: job({ job_id: title, title }) })),
    access: more.may ?? reads(),
  });
  const right = { key: "topic:mood", at_night: false, since: "2026-12-12T10:20:00+01:00" };
  let rights = (more.alerts ?? []).map((what) => ({ ...right, right_id: what, what }));
  const user = { heinzel: sessionId, name: "Helmi", times: 1, jobs: [], last: null };
  const skills = Object.entries(more.skills ?? {}).map(([title, off]) => ({
    ...{ name: title.toLowerCase(), title, description: `${title}. Use it when asked.`, state: "on", comes_with: "" },
    users: [{ ...user, off }],
  }));
  mockApi({
    "/api/heinzel/skills": () => ({ skills, folder: "/made-up/Skills", problems: [] }),
    "/api/heinzel/skill-switch": async (request: Request) => {
      const { name, on } = await request.clone().json();
      const pressed = skills.find((one) => one.name === name);
      if (pressed) pressed.users = [{ ...user, off: !on }];
      return pressed;
    },
    "/api/heinzel/alert-rights": () => ({ session_id: sessionId, rights }),
    "/api/heinzel/end-alert-right": async (request: Request) => {
      const { right_id: gone } = await request.clone().json();
      rights = rights.filter((one) => one.right_id !== gone);
      return { session_id: sessionId, rights };
    },
    "/api/heinzel/jobs": jobs,
    "/api/heinzel/given-folders": { machine: "Kitchen Mac", folders: more.folders ?? [] },
    "/api/heinzel/data-rights": {
      session_id: sessionId,
      ai: "Claude",
      allowed: (more.always ?? []).map((kind) => ({ kind, since: "2026-12-12T10:20:00+01:00" })),
      hours: more.hours ?? [],
      questions: [],
      missed: [],
      kept_in: null,
    },
    "/api/heinzel/level": { ...level, provider: more.provider ?? null },
    "/api/ai/access/list": access,
    "/api/ai/models": {
      access: "claude-code",
      title: "Claude Code",
      billing: more.billing ?? null,
      models: [],
      efforts: [],
    },
    "/api/ai/usage": {
      breakdowns: {
        heinzel: [
          {
            key: sessionId,
            name: "Helmi",
            cost_usd: 0.9,
            covered_usd: more.billing === "plan" ? 0.9 : 0,
            runs: 3,
            unpriced: 0,
          },
        ],
      },
    },
    "/api/heinzel/changes": { session_id: sessionId, changes: more.changes ?? [], more: false },
  });
  return renderPage(
    <>
      <Lines snapshot={snapshot} jobs={jobs} row={more.row} leave={more.leave} />
      <HistoryLine snapshot={snapshot} jobs={jobs} />
    </>,
  );
}

describe("what a Heinzel works with", () => {
  it("says what it may look at", async () => {
    shown({ may: reads("calendar", "mail") });
    expect(
      await screen.findByRole("button", {
        name: "Helmi may look at your calendars and your mail",
      }),
    ).toBeVisible();
  });

  const folder = (name: string, change: boolean, why = "") => ({ name, path: `/Users/ada/${name}`, change, why });
  it.each([
    [[folder("Choir", false)], "Helmi may look at your mail and the folder “Choir”"],
    [[folder("Choir", true)], "Helmi may look at your mail, and look at and change files in “Choir”"],
    [[folder("Choir", false, "It is not there now.")], "Helmi may look at your mail"],
  ])("names the folders it was given, and what it may do there: %#", async (folders, says) => {
    shown({ may: reads("mail"), folders });
    await userEvent.click(await screen.findByRole("button", { name: says }));
    expect(await screen.findByRole("button", { name: /^Take back.*Choir/ })).toBeVisible();
  });

  it("names what it may read for an hour, and until when, only while the hour runs", async () => {
    vi.useFakeTimers({ now: new Date("2026-12-12T10:20:00+01:00"), shouldAdvanceTime: true });
    try {
      shown({ always: ["mail"], hours: [{ kind: "calendar", until: "2026-12-12T11:00:00+01:00" }] });
      const both = "Helmi may look at your mail and your calendars (until 11:00)";
      expect(await screen.findByRole("button", { name: both })).toBeVisible();
      act(() => void vi.advanceTimersByTime(41 * 60_000));
      expect(await screen.findByRole("button", { name: "Helmi may look at your mail" })).toBeVisible();
    } finally {
      vi.useRealTimers();
    }
  });

  it("never says that it asks first while an hour runs, and names what is always allowed only once", async () => {
    const until = new Date(Date.now() + 3_600_000).toISOString();
    shown({ hours: [{ kind: "calendar", until }] });
    expect(
      await screen.findByRole("button", { name: /^Helmi may look at your calendars \(until \d\d:\d\d\)$/ }),
    ).toBeVisible();
    expect(screen.queryByText("Helmi asks before looking at anything")).not.toBeInTheDocument();
    cleanup();
    shown({ may: reads("calendar"), always: ["calendar"], hours: [{ kind: "calendar", until }] });
    expect(await screen.findByRole("button", { name: "Helmi may look at your calendars" })).toBeVisible();
  });

  it("says how many skills it can use, and a switch behind the line changes that", async () => {
    const { container } = shown({ skills: { Bread: false, Garden: false, Bike: true } });
    await userEvent.click(await screen.findByRole("button", { name: "Helmi can use 2 skills" }));
    await expectAccessible(container);
    await userEvent.click(await screen.findByRole("switch", { name: "Garden" }));
    expect(await screen.findByRole("button", { name: "Helmi can use 1 skill: Bread" })).toBeVisible();
    await userEvent.click(screen.getByRole("switch", { name: "Bread" }));
    expect(
      await screen.findByRole("button", { name: "All skills are switched off for Helmi", expanded: true }),
    ).toBeVisible();
    expect(screen.getAllByRole("switch")).toHaveLength(3);
  });

  it("says that there is no skill yet, and makes room before it leads to the first one", async () => {
    const left = vi.fn();
    const leave = (go: () => void) => () => {
      left();
      go();
    };
    const { router } = shown({ leave });
    await userEvent.click(await screen.findByRole("button", { name: "Helmi has no skill yet" }));
    await userEvent.click(screen.getByRole("button", { name: "All skills" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/heinzel/skills"));
    expect(left).toHaveBeenCalledTimes(1);
  });

  it("says what it may alert to, and takes it back there", async () => {
    const { container } = shown({ alerts: ["New in #mood", "Mail from the school"] });
    await userEvent.click(await screen.findByRole("button", { name: "Helmi alerts you at once to 2 things" }));
    await userEvent.click(await screen.findByRole("button", { name: "Take it back: Mail from the school" }));
    expect(await screen.findByRole("button", { name: "Helmi alerts you at once to “New in #mood”" })).toBeVisible();
    await expectAccessible(container);
    await userEvent.click(screen.getByRole("button", { name: "Take it back: New in #mood" }));
    const none = { name: "Helmi brings nothing up on your screen any more", expanded: true };
    expect(await screen.findByRole("button", none)).toBeVisible();
    await waitFor(() => expect(screen.getByText("To have an alert again, say so in the chat.")).toHaveFocus());
  });

  it("has no line for alerts before one was allowed", async () => {
    shown();
    await screen.findByRole("button", { name: "Helmi asks before looking at anything" });
    expect(screen.queryByText(/alerts you|on your screen/)).not.toBeInTheDocument();
  });

  it("says that it asks first where it may look at nothing", async () => {
    shown();
    expect(await screen.findByRole("button", { name: "Helmi asks before looking at anything" })).toBeVisible();
  });

  it.each([
    [{ billing: "plan" }, "Helmi thinks with Claude, an AI", "Your subscription to Claude pays for Helmi"],
    [{ billing: "api" }, "Helmi thinks with Claude, an AI", "This month Helmi cost you about 90 cents"],
    // Who pays is known only for the AI hz uses where nothing else is chosen; what it cost is known anyway.
    [{ billing: "plan", provider: "larch" }, "Helmi thinks with Larch, an AI", "Your subscription pays for Helmi"],
  ])("says which AI it thinks with and who pays, and a press shows what it used: %o", async (more, thinks, pays) => {
    const { container } = shown(more);
    expect(await screen.findByRole("button", { name: thinks })).toBeVisible();
    await userEvent.click(await screen.findByRole("button", { name: pays }));
    expect(await screen.findByText("about 90 cents for 3 answers")).toBeVisible();
    await expectAccessible(container);
  });

  const at = "2026-12-12T10:20:00+01:00";
  const change = { change_id: "change-1", at, by: "person", kind: "changed", title: "", line: "Its name", undoes: [] };
  const made = { ...change, change_id: "change-2", kind: "made", title: "My week", parts: [] };
  it.each([
    // What it came with is no change to hz: it is named here all the same.
    ["set up with “What is on today”", ["What is on today"], []],
    ["set up with “What is on today” and 2 more", ["What is on today", "Dinners", "My week"], []],
    [/^History: “My week” set up .*10:20$/, ["My week"], [made, change]],
    [/^History: changed 2 times, last .*10:20$/, ["My week"], [change, made]],
  ])("names in its history what was set up: %s", async (says, jobs, changes) => {
    shown({ jobs, changes });
    const line = await screen.findByText(typeof says === "string" ? `History: ${says}` : says);
    expect(line.closest("button") !== null).toBe(changes.length > 0);
  });

  it("says that nothing changed yet", async () => {
    shown();
    expect(await screen.findByText("History: nothing changed yet")).toBeVisible();
  });

  it.each([
    ["use", "Helmi asks before looking at anything"],
    ["ai", "Helmi thinks with Claude, an AI"],
    ["cost", "Your subscription to Claude pays for Helmi"],
    ["skills", "Helmi has no skill yet"],
    ["alerts", "Helmi alerts you at once to “New in #mood”"],
  ])("stands open at %s when an address names it, and no other line does", async (row, says) => {
    shown({ billing: "plan", alerts: ["New in #mood"], row });
    expect(await screen.findByRole("button", { name: says })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getAllByRole("button", { expanded: true })).toHaveLength(1);
  });

  it("is given the way out by the tab, and its row by the address", async () => {
    shown();
    cleanup();
    const left = vi.fn();
    const leave = (go: () => void) => () => {
      left();
      go();
    };
    renderPage(
      <Customize
        {...{ sessionId, snapshot, leave, name: "Helmi", size: "beside", newest: "", retired: false, toAll: null }}
        {...{ summary: undefined, known: null, chatSeen: true, row: "skills", openRow: () => {} }}
      />,
    );
    const open = { name: "Helmi has no skill yet", expanded: true };
    expect(await screen.findByRole("button", open)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Make one in the chat" }));
    expect(left).toHaveBeenCalledTimes(1);
  });
});

it("says nothing of its AI and of what it cost before hz has said it", async () => {
  mockApi({
    "/api/heinzel/data-rights": {
      ...{ session_id: sessionId, ai: "", allowed: [], hours: [], questions: [], missed: [], kept_in: null },
    },
    "/api/heinzel/level": () => new Promise(() => {}),
    "/api/ai/usage": () => new Promise(() => {}),
  });
  renderPage(<Lines snapshot={snapshot} jobs={heinzelJobs({ session_id: sessionId })} />);
  expect((await screen.findAllByRole("listitem")).length).toBeGreaterThan(1);
  await act(() => new Promise((done) => setTimeout(done, 50)));
  expect(screen.queryByText(/nothing this month|no AI|cost/i)).toBeNull();
});
