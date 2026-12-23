// Every panel that keeps what it read last obeys one rule (`@/api/standing`): after a failed read it stays readable, says
// since when it is not fresh, and what would act on a meeting goes; a refused sign-in ends it, also when the next read
// fails for another reason; a successful read brings everything back. A panel that starts to keep data gets a row here.
import type { QueryClient } from "@tanstack/react-query";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api/client";
import { ReadError, refusedRead, standing } from "@/api/standing";
import { Providers, queryClient } from "@/app/providers";
import { FIXTURES } from "@/calendar/fixtures";
import { MeetingProvider } from "@/calendar/MeetingCards";
import { CalendarPanel } from "@/layout/CalendarPanel";
import { MenuBarSurface } from "@/layout/MenuBarCalendar";
import { MenuBarSections } from "@/layout/MenuBarSections";
import { InstalledView, type ViewEntry } from "@/plugins/Views";
import { doctor, shell } from "./fixtures";
import { mockApi } from "./render";
import { renderAt } from "./renderApp";

// A running meeting and the next one, without the countdown, whose own buttons have their tests.
const CARDS = FIXTURES["now-overlap"];
const NOW = CARDS?.now as string;
const ID = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = (minutes: number) => new Date(Date.parse(NOW) + minutes * 60_000).toISOString();
const planning = {
  id: "q1",
  title: "Quarterly planning",
  start: at(-10),
  end: at(50),
  all_day: false,
  response: "pending",
  attendees: [{ name: "Me", email: "me@example.com", response: "pending" }],
  conference_url: "https://meet.example.com/abc",
};
const week = {
  timezone: "UTC",
  since: "2026-12-06T23:00:00Z",
  until: "2026-12-13T23:00:00Z",
  events: [planning],
  problem: null,
  fix: null,
  calendars: [{ id: "a", title: "A", primary: true }],
  adapter: "fake",
  excluded: [],
  answerable: true,
};
const calendars = {
  "/api/org/meetings": CARDS,
  "/api/org/calendar": week,
  "/api/org/calendar-reminders-status": { enabled: true, service: "running", owner: "daemon" },
  "/api/system/ui/widgets": [],
};
const view = (slot: ViewEntry["slot"]): ViewEntry => ({
  id: "example:tasks",
  title: "Tasks",
  fallback: "Use the CLI.",
  slot,
  order: 0,
  refresh: 60,
  abi: 1,
  section: null,
  route: null,
  bundle: "/plugin-assets/example/tasks/index.js",
  styles: [],
  actions: {},
  source: { path: "/example/tasks", method: "GET", query: {} },
  problem: null,
});
const Tasks = ({ data }: { data: unknown }) => <p>{`Tasks: ${(data as { count?: number } | undefined)?.count}`}</p>;

/** Mounts `children` with the app's own client, whose cache holds the rule. */
function own(children: React.ReactNode, client: QueryClient = queryClient()) {
  render(
    <Providers client={client}>
      <MemoryRouter>{children}</MemoryRouter>
    </Providers>,
  );
  return client;
}
function plugin(slot: ViewEntry["slot"]) {
  const client = queryClient();
  client.setQueryData(["view-factory", "example:tasks", "/plugin-assets/example/tasks/index.js"], () => Tasks);
  return own(<InstalledView entry={view(slot)} onClose={() => undefined} />, client);
}
const app = (path: string) => renderAt(path).client;

type Row = {
  panel: string;
  /** What the panel reads: these answers fail, everything else goes on answering. */
  reads: Record<string, unknown>;
  mount: () => QueryClient | undefined;
  /** What it shows from them. */
  shows: () => HTMLElement[];
  since: RegExp;
  /** What acts on what it shows, while it is fresh. */
  acts?: () => HTMLElement[];
  ready?: () => Promise<unknown>;
  /** It closed with the refusal: the person opens it anew. */
  again?: boolean;
};
const VIEW = /^Not up to date · as of \d\d:\d\d$/;
const CALENDAR = /^Offline · as of \d\d:\d\d$/;
const joins = () => [
  ...screen.queryAllByRole("button", { name: /^Join/ }),
  ...screen.queryAllByRole("link", { name: /^Join/ }),
];
const agenda = {
  "/api/org/agenda": { current: planning, next: null, problem: null, timezone: "UTC" },
};

const PANELS: Row[] = [
  {
    panel: "a plugin's page",
    reads: { "/api/example/tasks": { count: 3 } },
    mount: () => plugin("page"),
    shows: () => screen.queryAllByText("Tasks: 3"),
    since: VIEW,
  },
  {
    panel: "a plugin's view in the sidebar",
    reads: { "/api/example/tasks": { count: 3 } },
    mount: () => plugin("sidebar"),
    shows: () => screen.queryAllByText("Tasks: 3"),
    since: VIEW,
  },
  {
    panel: "a page of the app",
    reads: { "/api/system/doctor": doctor },
    mount: () => app("/doctor"),
    shows: () => within(screen.getByRole("main")).queryAllByText(/uv is not on PATH/),
    since: VIEW,
  },
  {
    panel: "the chat",
    reads: {
      "/api/heinzel/sessions": {
        sessions: [{ session_id: ID, name: "Helmi", state: "awake", last_seq: 1, updated_at: NOW }],
      },
      "/api/heinzel/session": {
        session_id: ID,
        heinzel_id: ID,
        name: "Helmi",
        messages: [{ id: "m1", seq: 1, role: "user", text: "private words", status: "completed" }],
      },
    },
    mount: () => app("/profile"),
    shows: () => screen.queryAllByText("private words"),
    since: VIEW,
  },
  {
    panel: "the notices",
    reads: {
      "/api/system/notify/list": {
        notices: [
          { id: "n1", kind: "draft", title: "A draft waits", body: "", route: "/", at: NOW, due: NOW, key: "k" },
        ],
        waiting: 0,
        native: "",
      },
    },
    mount: () => app("/profile?panel=notifications"),
    shows: () => screen.queryAllByText("A draft waits"),
    since: VIEW,
  },
  {
    panel: "the footer's calendar item",
    reads: agenda,
    mount: () => app("/profile"),
    shows: () => screen.queryAllByRole("button", { name: /^Calendar: .*In Quarterly planning/ }),
    since: /^Calendar: Offline · as of \d\d:\d\d; In Quarterly planning/,
  },
  {
    panel: "the footer's calendar pane",
    reads: { ...agenda, "/api/org/meetings": CARDS },
    mount: () => app("/profile"),
    ready: async () => {
      fireEvent.click(await screen.findByRole("button", { name: /^Calendar: / }));
    },
    shows: () => within(screen.getByRole("region", { name: "Calendar summary" })).queryAllByText(/Quarterly planning/),
    since: CALENDAR,
    acts: joins,
  },
  {
    panel: "the menu bar page",
    reads: agenda,
    mount: () => {
      render(<MenuBarSurface />);
      return undefined;
    },
    shows: () => screen.queryAllByText(/In Quarterly planning/),
    since: CALENDAR,
    acts: joins,
  },
  {
    panel: "the menu bar window",
    reads: { "/api/org/meetings": CARDS, "/api/org/calendar": week },
    mount: () =>
      own(
        <MeetingProvider>
          <MenuBarSections layout={{ meetings: ["meetings", "calendar"], plugins: [] }} />
        </MeetingProvider>,
      ),
    shows: () => screen.queryAllByText(/Quarterly planning/),
    since: CALENDAR,
    acts: joins,
  },
  {
    panel: "Today's meeting tile",
    reads: { "/api/org/meetings": CARDS },
    mount: () => app("/"),
    shows: () => screen.queryAllByRole("heading", { name: "Quarterly planning" }),
    since: CALENDAR,
    acts: joins,
  },
  {
    panel: "the calendar beside the page",
    reads: { "/api/org/meetings": CARDS, "/api/org/calendar": week },
    mount: () => own(<CalendarPanel onClose={() => undefined} />),
    shows: () => screen.queryAllByText(/Quarterly planning/),
    since: CALENDAR,
    acts: joins,
  },
  {
    panel: "a meeting's details",
    reads: { "/api/org/calendar": week },
    mount: () => own(<CalendarPanel onClose={() => undefined} />),
    ready: async () => {
      fireEvent.click(await screen.findByRole("button", { name: /Quarterly planning.*Not answered/ }));
    },
    again: true,
    shows: () => screen.queryAllByRole("dialog", { name: "Quarterly planning" }),
    since: CALENDAR,
    acts: () =>
      screen
        .queryAllByRole("dialog", { name: "Quarterly planning" })
        .flatMap((sheet) => within(sheet).queryAllByRole("button", { name: /^(Join|Accept|Maybe|Decline)/ })),
  },
];

beforeEach(() => {
  localStorage.clear();
  sessionStorage.setItem("hz.token", "test");
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(new Date(NOW));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

const said = (words: RegExp) => [
  ...screen.queryAllByText(words),
  ...screen.queryAllByRole("button", { name: words }).filter((element) => element.closest("footer")),
];

describe.each(PANELS)("$panel", ({ reads, mount, shows, since, acts, ready, again }) => {
  let status = 200;
  const start = async () => {
    status = 200;
    const failing = Object.fromEntries(
      Object.entries(reads).map(([path, body]) => [
        path,
        () => (status === 200 ? body : { status, body: { error: "no" } }),
      ]),
    );
    mockApi({ ...shell, "/api/system/doctor": doctor, "/api/system/daemon/jobs": [], ...calendars, ...failing });
    const client = mount();
    await ready?.();
    await vi.waitFor(() => expect(shows().length).toBeGreaterThan(0), 5000);
    return async (next: number) => {
      status = next;
      await act(async () => {
        // Not a view's bundle: that is a file, and there is none here.
        void client?.refetchQueries({ type: "active", predicate: ({ queryKey }) => queryKey[0] !== "view-factory" });
        await vi.advanceTimersByTimeAsync(62_000); // every panel reads again within a minute, and once more on a 5xx
      });
    };
  };

  it("stays readable after a failed read, says since when, and nothing acts on it", async () => {
    const refresh = await start();
    expect(said(since)).toHaveLength(0);
    if (acts) expect(acts().length).toBeGreaterThan(0);
    await refresh(503);
    expect(shows().length).toBeGreaterThan(0);
    expect(said(since).length).toBeGreaterThan(0);
    if (acts) expect(acts()).toHaveLength(0);
    await refresh(200);
    expect(said(since)).toHaveLength(0);
    if (acts) expect(acts().length).toBeGreaterThan(0);
  });

  it.each([401, 403])("ends with a refused sign-in (%s) until a read succeeds again", async (refused) => {
    const refresh = await start();
    await refresh(refused);
    expect(shows()).toHaveLength(0);
    if (acts) expect(acts()).toHaveLength(0);
    await refresh(503);
    expect(shows()).toHaveLength(0);
    expect(said(since)).toHaveLength(0);
    await refresh(200);
    if (again) await ready?.();
    await vi.waitFor(() => expect(shows().length).toBeGreaterThan(0), 5000);
  });
});

describe("the rule itself", () => {
  const read = (data: unknown, error: unknown, dataUpdatedAt = 1000) => ({ data, error, dataUpdatedAt });

  it.each([
    ["nothing read yet", [read(undefined, null)], { shown: false, act: false, since: null }],
    ["never answered", [read(undefined, new Error("late"))], { shown: false, act: false, since: null }],
    ["fresh", [read(1, null)], { shown: true, act: true, since: null }],
    ["the last read failed", [read(1, new ApiError(503, "busy"))], { shown: true, act: false, since: 1000 }],
    ["refused", [read(1, new ReadError(401, "who?"))], { shown: false, act: false, since: null }],
    [
      "one of two failed",
      [read(1, null, 5000), read(2, new Error("late"), 3000)],
      { shown: true, act: false, since: 3000 },
    ],
    [
      "both failed: the older time counts",
      [read(1, new Error("x"), 5000), read(2, new Error("y"), 3000)],
      { shown: true, act: false, since: 3000 },
    ],
    [
      "one of two refused",
      [read(1, null), read(2, new ApiError(403, "no"))],
      { shown: false, act: false, since: null },
    ],
  ])("%s", (_name, reads, expected) => {
    expect(standing(...reads)).toEqual(expected);
  });

  it("knows a refusal from any other failure", () => {
    expect([401, 403].map((status) => refusedRead(new ApiError(status, "")))).toEqual([true, true]);
    expect([new ApiError(404, ""), new ReadError(503, ""), new Error("401"), null].map(refusedRead)).toEqual([
      false,
      false,
      false,
      false,
    ]);
  });
});
