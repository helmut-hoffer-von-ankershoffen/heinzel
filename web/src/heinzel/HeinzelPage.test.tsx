// The Heinzel's page at /heinzel/:id: what stands on it and in which order in each state, and the focus on its heading.

import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TABS } from "@/chat/inside/parts";
import { t } from "@/i18n";
import { posted, renderPage, sessionId, snapshot } from "@/test/heinzelPage";
import { heinzelJobs, job, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { HeinzelPage } from "./HeinzelPage";

afterEach(() => sessionStorage.clear());

const sessions = {
  sessions: [
    {
      session_id: sessionId,
      name: "Helmi",
      state: "awake",
      last_seq: 1,
      updated_at: "2026-11-14T09:00:00Z",
      waiting_count: 0,
      runs_last_hour: 0,
      queued_runs: 0,
      last_run_failed: false,
      last_approved_at: null,
      activity: "proud",
    },
  ],
};

const FILE = {
  session_id: sessionId,
  request_id: "file-1",
  provider: "google",
  provenance: "principal-submitted",
  kind: "document",
  ref: "https://docs.google.com/document/d/abcdefghijk/edit",
};

describe("the Heinzel's page", () => {
  const headings = () => screen.getAllByRole("heading", { level: 2 }).map((item) => item.textContent);

  it("says who it is, takes words for its chat, and shows what comes when; the rest is a press away", async () => {
    mockApi({
      "/api/heinzel/session": snapshot,
      "/api/heinzel/sessions": sessions,
      "/api/heinzel/jobs": heinzelJobs({ jobs: [view()] }),
      "/api/heinzel/changes": { session_id: sessionId, changes: [], more: false },
      "/api/heinzel/own-schedule": {
        session_id: sessionId,
        entries: [
          {
            entry_id: "own-washing",
            line: "Looks whether the washing machine is done, every hour until 18:00 today",
            prompt: "Look whether it is done.",
            state: "on",
            next_at: "2026-03-04T06:25:00Z",
            done: 0,
            by_person: false,
            after_reading: false,
            standing: false,
          },
        ],
        today: 0,
        a_day: 48,
      },
    });
    const { container } = renderPage(<HeinzelPage />);
    const heading = await screen.findByRole("heading", { name: "Helmi", level: 1 });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(await screen.findByRole("textbox", { name: "Tell Helmi what to change" })).toBeVisible();
    expect(headings()).toEqual(["What Helmi does by itself", "Inside Helmi", "Older arrangements", "Older records"]);
    expect(screen.getAllByRole("tab").map((tab) => tab.textContent)).toEqual(TABS.map((tab) => t(`inside.tab.${tab}`)));
    expect(screen.queryByRole("button", { name: /Retire/ })).not.toBeInTheDocument();
    expect(container).not.toHaveTextContent("c".repeat(16));
    await expectAccessible(container);
  });

  it("says on one of its lines what may alert, and takes that back there", async () => {
    let rights = [
      { right_id: "right-1", key: "topic:mood", what: "New in #mood", at_night: false, since: "2026-03-04T06:25:00Z" },
    ];
    const { calls } = mockApi({
      "/api/heinzel/session": snapshot,
      "/api/heinzel/sessions": sessions,
      "/api/heinzel/jobs": heinzelJobs({ jobs: [view()] }),
      "/api/heinzel/changes": { session_id: sessionId, changes: [], more: false },
      "/api/heinzel/alert-rights": () => ({ session_id: sessionId, rights }),
      "/api/heinzel/end-alert-right": () => {
        rights = [];
        return { session_id: sessionId, rights };
      },
    });
    renderPage(<HeinzelPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Helmi alerts you at once to “New in #mood”" }));
    await userEvent.click(await screen.findByRole("button", { name: "Take it back: New in #mood" }));
    expect(
      await screen.findByRole("button", { name: "Helmi brings nothing up on your screen any more" }),
    ).toBeVisible();
    expect(await posted(calls, "/heinzel/end-alert-right")[0]?.json()).toEqual({
      session_id: sessionId,
      right_id: "right-1",
    });
  });

  it("does an example at one press, asks for what it needs, and takes it back with Undo", async () => {
    const before = heinzelJobs({ role: "", jobs: [], access: { may: [] }, readable: ["calendar"], sources: [] });
    let now = before;
    let changes: object[] = [];
    const { calls } = mockApi({
      "/api/heinzel/session": { ...snapshot, schedule: null },
      "/api/heinzel/sessions": sessions,
      "/api/heinzel/jobs": () => now,
      "/api/heinzel/changes": () => ({ session_id: sessionId, changes, more: false }),
      "/api/heinzel/save-job": async (request: Request) => {
        const { title, task, at, days, tell } = await request.clone().json();
        expect({ title, at, days, tell }).toEqual({
          title: "What is on today",
          at: ["07:00"],
          days: [],
          tell: "every-time",
        });
        const when = {
          times: at,
          days,
          every_minutes: null,
          first: null,
          last: null,
          but: null,
          of_month: null,
          not_after: null,
        };
        now = { ...now, jobs: [view({ job: job({ job_id: "job-new", title, task, when }), last_run: null })] };
        changes = [
          {
            change_id: "change-1",
            at: "2026-12-26T12:00:00+01:00",
            by: "person",
            kind: "made",
            job_id: "job-new",
            title,
            line: `New: “${title}”`,
            parts: [],
            undoes: [],
            undo: { also: [], result: [] },
          },
        ];
        return now;
      },
      "/api/heinzel/ask-access": {},
      "/api/heinzel/undo-change": () => {
        now = before;
        changes = [];
        return { session_id: sessionId, changes, more: false };
      },
      "/api/heinzel/latest-scheduled-agent-proposal": null,
    });
    const user = userEvent.setup();
    const { container } = renderPage(<HeinzelPage />);
    expect(await screen.findByRole("textbox", { name: "What should Helmi do for you?" })).toBeVisible();
    const list = screen.getByRole("list", { name: "Or press one, and Helmi does it from then on:" });
    expect(within(list).getAllByRole("button")).toHaveLength(3);
    expect(headings()[0]).toBe("What Helmi does by itself");
    expect(headings()).not.toContain("Older arrangements");
    expect(container).not.toHaveTextContent(/no schedule|use a tool you did not approve|no terms/i);
    await user.click(within(list).getByRole("button", { name: "Every morning at 7: what is on today" }));
    expect(await screen.findByText("Helmi does this from now on.")).toHaveAttribute("role", "status");
    expect(list).not.toBeInTheDocument();
    expect(await posted(calls, "/heinzel/ask-access")[0]?.json()).toMatchObject({
      access: { may: [{ kind: "read", data: "calendar" }] },
    });
    expect(posted(calls, "/heinzel/chat")).toHaveLength(0);
    await expectAccessible(container);
    await user.click(await screen.findByRole("button", { name: /^Undo: New: / }));
    expect(await screen.findByRole("list", { name: /^Or press one/ })).toBeVisible();
    await waitFor(() => expect(screen.getByRole("heading", { name: "What Helmi does by itself" })).toHaveFocus());
    expect(posted(calls, "/heinzel/save-job")).toHaveLength(1);
  });

  it("puts what should change into the box of its chat, and sends nothing", async () => {
    const { calls } = mockApi({
      "/api/heinzel/session": snapshot,
      "/api/heinzel/sessions": sessions,
      "/api/heinzel/jobs": heinzelJobs({ jobs: [view()] }),
    });
    renderPage(<HeinzelPage />);
    const box = await screen.findByRole("textbox", { name: "Tell Helmi what to change" });
    await userEvent.type(box, "Write at eight");
    await userEvent.click(screen.getByRole("button", { name: "To the chat" }));
    expect(box).toHaveValue("");
    expect(sessionStorage.getItem(`hz.durable.composer.${sessionId}`)).toContain("Write at eight");
    expect(posted(calls, "/heinzel/chat")).toHaveLength(0);
  });

  it("says once that its AI doesn't answer, and takes no words that nobody would answer", async () => {
    const problem = "Claude isn't signed in on this computer.";
    mockApi({
      "/api/heinzel/session": { ...snapshot, schedule: null },
      "/api/heinzel/sessions": sessions,
      "/api/heinzel/jobs": heinzelJobs({ jobs: [view()], problem, service: false }),
    });
    renderPage(<HeinzelPage />);
    expect(await screen.findAllByText(new RegExp(problem))).toHaveLength(1);
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "What Helmi does by itself" })).toBeInTheDocument();
    expect(screen.queryByText(/next:/)).not.toBeInTheDocument();
    expect(screen.getByText(/^Waits until Helmi's AI works again · /)).toBeVisible();
    expect(screen.queryByText("On", { exact: true })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Settings, AI" })).toHaveAttribute(
      "href",
      expect.stringMatching(/settings=ai$/),
    );
  });

  it("says once that nothing comes by itself while the background service is off, with the press that helps", async () => {
    mockApi({
      "/api/heinzel/session": { ...snapshot, schedule: null },
      "/api/heinzel/sessions": sessions,
      "/api/heinzel/jobs": heinzelJobs({ jobs: [view()], service: false }),
      "/api/system/daemon/status": { installed: false, supported: true, paused: false },
    });
    renderPage(<HeinzelPage />);
    expect(await screen.findByText("No job starts by itself, because the background service is off.")).toBeVisible();
    expect(screen.queryByText(/next:/)).not.toBeInTheDocument();
    expect(screen.getByText(/^Waits for hz's background service · /)).toBeVisible();
    await waitFor(() => expect(screen.getByRole("button", { name: "Turn it on" })).toBeEnabled());
  });

  it.each([
    [false, "says that nothing wakes it either, when only a reminder would come"],
    [true, "says nothing of the service to one that has nothing but what hz gives every Heinzel"],
  ])("with the service off and what stands for all being %s, it %s", async (standing) => {
    const entry = { entry_id: "own-1", line: "Asks what you are grateful for, every day at 07:00", prompt: "Ask." };
    const rest = { state: "on", next_at: null, done: 0, by_person: false, after_reading: false, standing };
    const own = { session_id: sessionId, entries: [{ ...entry, ...rest }], today: 0, a_day: 48, last_run: "" };
    mockApi({
      "/api/heinzel/session": { ...snapshot, schedule: null },
      "/api/heinzel/sessions": sessions,
      "/api/heinzel/jobs": heinzelJobs({ jobs: [], service: false }),
      "/api/heinzel/own-schedule": { ...own, works: false },
      "/api/system/daemon/status": { installed: false, supported: true, paused: false },
    });
    renderPage(<HeinzelPage />);
    await screen.findByText(/^Asks what you are grateful for/);
    const says = "Nothing wakes it and no job starts by itself, because the background service is off.";
    if (standing) expect(screen.queryByText(says)).not.toBeInTheDocument();
    else expect(await screen.findByText(says)).toBeVisible();
  });

  it("says on a phone on which computer to sign in", async () => {
    const problem = "Claude isn't signed in, so your Heinzels can't answer.";
    const claude = { name: "claude-code", title: "Claude Code", status: "not signed in", heinzels: true };
    mockApi({
      "/api/heinzel/session": { ...snapshot, schedule: null },
      "/api/heinzel/sessions": sessions,
      "/api/heinzel/jobs": heinzelJobs({ jobs: [view()], problem }),
      "/api/heinzel/level": {
        session_id: sessionId,
        level: "auto",
        provider: null,
        model: null,
        problem,
        runs_as: null,
      },
      "/api/ai/access/list": { selected: "claude-code", options: [claude] },
    });
    vi.stubGlobal("location", { ...window.location, hostname: "larch.tail.example" });
    try {
      renderPage(<HeinzelPage />);
      const words = `${problem} Your Heinzels live on your computer “larch”: sign in there, under Settings, AI.`;
      expect(await screen.findByText(words)).toBeVisible();
      expect(screen.getByText(/^Waits until you sign in · /)).toBeVisible();
      expect(screen.getByText("Waits", { exact: true })).toBeVisible();
      expect(screen.queryByText("On", { exact: true })).not.toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("shows the way to one that lives in another workspace, and says when nobody has it", async () => {
    const there = {
      id: sessionId,
      name: "Nele",
      workspace: "Larch",
      home: "https://larch.example",
      path: `/heinzel/${sessionId}`,
      look: { age: "grown", build: "regular", accessories: [] },
      jobs: [],
      there: true,
      heard: null,
    };
    let heinzels: object[] = [there];
    mockApi({
      "/api/heinzel/session": { status: 404, body: { error: "There is no such chat" } },
      "/api/heinzel/sessions": sessions,
      "/api/heinzel/neighbours": () => ({ heinzels }),
    });
    const first = renderPage(<HeinzelPage />);
    const link = await screen.findByRole("link", { name: /^Nele/ });
    expect(link).toHaveAttribute("href", `https://larch.example/heinzel/${sessionId}`);
    expect(link).toHaveTextContent("Larch");
    first.unmount();
    heinzels = [];
    renderPage(<HeinzelPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("This Heinzel could not be loaded.");
  });

  it("leaves the focus in a menu opened while the page loaded, so the menu stays open", async () => {
    mockApi({ "/api/heinzel/session": snapshot, "/api/heinzel/sessions": sessions });
    const menu = document.body.appendChild(document.createElement("div"));
    menu.setAttribute("role", "dialog");
    const item = menu.appendChild(document.createElement("button"));
    item.focus();
    renderPage(<HeinzelPage />);
    await screen.findByRole("heading", { name: "Helmi", level: 1 });
    expect(item).toHaveFocus();
    menu.remove();
  });

  it("keeps the page, and a name half typed in it, while the Heinzel cannot be read", async () => {
    let there = true;
    mockApi({
      "/api/heinzel/session": () => (there ? snapshot : { status: 503, body: { error: "away" } }),
      "/api/heinzel/sessions": sessions,
    });
    const { client } = renderPage(<HeinzelPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Change the name" }));
    const name = screen.getByRole("textbox", { name: "Name" });
    await userEvent.type(name, " half writ");
    there = false;
    const read = ["heinzel", "session", sessionId];
    await act(async () => client.refetchQueries({ queryKey: read }));
    await waitFor(() => expect(client.getQueryState(read)?.status).toBe("error"));
    expect(screen.getByRole("textbox", { name: "Name" })).toBe(name);
    expect(name).toHaveValue("Helmi half writ");
  });

  it("says when the Heinzel cannot be loaded", async () => {
    mockApi({ "/api/heinzel/session": { status: 404, body: { error: "unknown" } } });
    renderPage(<HeinzelPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("This Heinzel could not be loaded.");
  });

  it("asks nothing for an address that is not a Heinzel", () => {
    const { calls } = mockApi({});
    renderPage(<HeinzelPage />, "/heinzel/not-a-heinzel");
    expect(screen.getByRole("alert")).toHaveTextContent("This Heinzel could not be loaded.");
    expect(calls).toHaveLength(0);
  });

  it("refuses a snapshot of another Heinzel", async () => {
    mockApi({ "/api/heinzel/session": { ...snapshot, session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW" } });
    renderPage(<HeinzelPage />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it.each([
    ["its files", [FILE], 1],
    ["nothing where it left nothing", [], 0],
  ])("says Retired for a retired Heinzel and keeps %s", async (_, artifacts, records) => {
    mockApi({
      "/api/heinzel/session": { ...snapshot, state: "retired" },
      "/api/heinzel/sessions": {
        sessions: [{ ...sessions.sessions[0], state: "retired", activity: "waiting_for_you", waiting_count: 1 }],
      },
      "/api/heinzel/personal-artifacts": { session_id: sessionId, artifacts },
    });
    renderPage(<HeinzelPage />);
    expect(await screen.findByText("Your Heinzel, retired: Helmi does nothing any more.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bring Helmi back" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: /look|name/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    await waitFor(() => expect(screen.queryAllByRole("region", { name: "Records" })).toHaveLength(records));
    expect(screen.queryByRole("region", { name: "Older records" })).not.toBeInTheDocument();
    expect(screen.queryByText("Scheduled Heinzel terms")).not.toBeInTheDocument();
  });
});
