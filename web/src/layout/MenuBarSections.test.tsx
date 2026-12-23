import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { queryClient } from "@/app/providers";
import { FIXTURES } from "@/calendar/fixtures";
import { mockApi } from "@/test/render";
import { MenuBarBoundary } from "./MenuBarBoundary";
import { MenuBarSections, menuBarLayout, sectionIds } from "./MenuBarSections";

const posted: Record<string, unknown>[] = [];
const panel = (detail: object) =>
  act(() => {
    window.dispatchEvent(new CustomEvent("heinzel:panel", { detail }));
  });

const binding = {
  session_id: "hz-01",
  request_id: "req-1",
  contract_request_id: "c-1",
  contract_revision: 3,
  cadence_seconds: 1800,
  status: "proposed",
};
const week = {
  timezone: "UTC",
  since: "2026-12-07T00:00:00Z",
  until: "2026-12-14T00:00:00Z",
  events: [],
  problem: null,
  fix: null,
  calendars: [{ id: "a", title: "A", primary: true }],
  excluded: [],
  adapter: "fake",
};

function answers(extra: Record<string, unknown> = {}) {
  return mockApi({
    "/api/org/meetings": FIXTURES["now-on-time-then"],
    "/api/org/calendar": week,
    "/api/system/ui/widgets": [
      {
        id: "clock:zones",
        module: "clock",
        plugin: "heinzel-clock",
        order: 300,
        refresh: 300,
        problem: null,
        menu_bar: "medium",
        title: "World clock",
        slots: { today: false },
        widget: { kind: "list", title: "World clock", items: [{ text: "Berlin", tone: "ok", detail: "at work" }] },
      },
    ],
    "/api/heinzel/sessions": {
      sessions: [{ session_id: "hz-01", name: "Bruno", waiting_count: 1, state: "waiting" }],
    },
    "/api/heinzel/agent-schedules": { session_id: "hz-01", items: [{ binding, status: "proposed" }] },
    ...extra,
  });
}

function mount(plugins = ["clock:zones"], client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <MenuBarSections layout={{ meetings: ["meetings", "calendar"], plugins }} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  posted.length = 0;
  sessionStorage.setItem("hz.token", "test");
  vi.stubGlobal("webkit", {
    messageHandlers: { heinzelMenuBar: { postMessage: (message: Record<string, unknown>) => posted.push(message) } },
  });
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(FIXTURES["now-on-time-then"]?.now as string));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("menuBarLayout", () => {
  const at = (search: string) => ({ search }) as Location;
  it("is the old pane without layout=sections", () => {
    expect(menuBarLayout(at("?surface=menubar-calendar"))).toBeNull();
  });
  it("reads the meetings column parts and the plugin sections", () => {
    expect(menuBarLayout(at("?layout=sections&meetings=meetings&plugins=clock:zones,weather:weather-today"))).toEqual({
      meetings: ["meetings"],
      plugins: ["clock:zones", "weather:weather-today"],
    });
    expect(menuBarLayout(at("?layout=sections"))).toEqual({ meetings: ["meetings", "calendar"], plugins: null });
  });
});

it("draws the cards, the calendar and the plugin section, and tells the host what it found", async () => {
  answers();
  mount();
  expect(await screen.findByRole("region", { name: /^Now/ })).toBeInTheDocument();
  expect(await screen.findByRole("region", { name: "World clock" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Open calendar in app" })).toBeInTheDocument();
  await waitFor(() =>
    expect(posted.map((message) => message.type)).toEqual(
      expect.arrayContaining(["ready", "sections", "meetings", "needs"]),
    ),
  );
  await waitFor(() => {
    const sections = posted.filter((message) => message.type === "sections").at(-1) as { items: { id: string }[] };
    expect(sections.items.map((item) => item.id)).toEqual(["clock:zones"]);
  });
  const needs = posted.find((message) => message.type === "needs") as { items: { title: string; session: string }[] };
  expect(needs.items).toEqual([expect.objectContaining({ title: "Bruno wants to check in", session: "hz-01" })]);
});

it.each([
  ["a failed read tells the host nothing, so what waits stays there", 503, ["Bruno wants to check in"]],
  ["a refused sign-in takes it back", 401, []],
])("%s", async (_name, status, titles) => {
  let up = true;
  const known = { session_id: "hz-01", items: [{ binding, status: "proposed" }] };
  answers({ "/api/heinzel/agent-schedules": () => (up ? known : { status, body: { error: "no" } }) });
  const client = queryClient();
  mount(undefined, client);
  const told = () => posted.filter((message) => message.type === "needs") as { items: { title: string }[] }[];
  await waitFor(() => expect(told()).toHaveLength(1));
  up = false;
  await act(() => client.refetchQueries({ queryKey: ["menubar", "needs"] }));
  await waitFor(() =>
    expect(
      told()
        .at(-1)
        ?.items.map((item) => item.title),
    ).toEqual(titles),
  );
  expect(told()).toHaveLength(titles.length ? 1 : 2);
});

describe("sectionIds", () => {
  it("reads every shape a Mac app sends and ignores junk", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    // Mac apps up to 0.9.78 send the query value, comma separated.
    expect(sectionIds("clock:zones,weather:hourly,weather:weather-today", "plugins")).toEqual([
      "clock:zones",
      "weather:hourly",
      "weather:weather-today",
    ]);
    expect(sectionIds("", "plugins")).toEqual([]);
    expect(sectionIds(["clock:zones", 3, null, ""], "plugins")).toEqual(["clock:zones"]);
    expect(sectionIds(null, "plugins")).toBeUndefined();
    expect(sectionIds(undefined, "plugins")).toBeUndefined();
    expect(sectionIds({ "clock:zones": true }, "junk-a")).toBeUndefined();
    expect(sectionIds(7, "junk-a")).toBeUndefined();
    expect(warn).toHaveBeenCalledTimes(1);
    warn.mockRestore();
  });
});

const threeWidgets = [
  ["clock:zones", "heinzel-clock", "World clock"],
  ["weather:hourly", "heinzel-weather", "Temperature and rain, next 24 hours"],
  ["weather:weather-today", "heinzel-weather", "Weather today"],
].map(([id, plugin, title], index) => ({
  id,
  module: id?.split(":")[0],
  plugin,
  order: 300 + index,
  refresh: 300,
  problem: null,
  menu_bar: "medium",
  title,
  slots: { today: false },
  widget: { kind: "list", title, items: [{ text: "Berlin", tone: "ok", detail: "at work" }] },
}));

it.each([
  ["the comma-joined string of a 0.9.78 Mac app", "clock:zones,weather:hourly,weather:weather-today"],
  ["an array", ["clock:zones", "weather:hourly", "weather:weather-today"]],
])("draws the three plugin sections when the host sends %s", async (_shape, plugins) => {
  answers({ "/api/system/ui/widgets": threeWidgets });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <MenuBarSections layout={{ meetings: ["meetings", "calendar"], plugins: ["clock:zones"] }} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await screen.findByRole("region", { name: "World clock" });
  await panel({ meetings: "meetings,calendar", plugins });
  expect(await screen.findByRole("region", { name: "Weather today" })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Temperature and rain, next 24 hours" })).toBeInTheDocument();
  expect(screen.queryByText(/could not be shown/)).not.toBeInTheDocument();
  await panel({ plugins: null });
  expect(screen.getByRole("region", { name: "Weather today" })).toBeInTheDocument();
});

it("opens a widget's detail page in the app from the section's Open button; one without a page has none", async () => {
  const widget = (id: string, title: string, detail: object | null) => ({
    id,
    module: id.split(":")[0],
    plugin: `heinzel-${id.split(":")[0]}`,
    order: 300,
    refresh: 300,
    problem: null,
    menu_bar: "medium",
    title,
    detail,
    slots: { today: false },
    widget: { kind: "list", title, items: [{ text: "Berlin", tone: "ok" }] },
  });
  answers({
    "/api/system/ui/widgets": [
      widget("weather:weather-today", "Weather", { kind: "navigate", path: "/plugins/weather/forecast" }),
      widget("clock:zones", "World clock", null),
    ],
  });
  mount(["weather:weather-today", "clock:zones"]);
  const weather = await screen.findByRole("region", { name: "Weather" });
  within(weather).getByRole("button", { name: "Open Weather" }).click();
  await waitFor(() =>
    expect(posted.filter((message) => message.type === "open")).toEqual([
      { type: "open", path: "/plugins/weather/forecast" },
    ]),
  );
  const clock = screen.getByRole("region", { name: "World clock" });
  expect(clock.querySelector("[data-widget-open]")).toBeNull();
});

it("leaves out a section the host did not ask for", async () => {
  answers();
  mount();
  await screen.findByRole("region", { name: "World clock" });
  await panel({ plugins: [] });
  expect(screen.queryByRole("region", { name: "World clock" })).not.toBeInTheDocument();
});

it("opens the day in the default browser on the host's calendar key, https only", async () => {
  answers();
  mount();
  await screen.findByRole("region", { name: /^Now/ });
  await panel({ key: "calendar" });
  expect(posted.filter((message) => message.type === "open-url")).toEqual([
    { type: "open-url", url: FIXTURES["now-on-time-then"]?.web_today },
  ]);
});

describe("Approve on a check-in proposal", () => {
  const chat = (action: object) => ({
    id: "chat-1",
    personal_session_id: "hz-01",
    actions: [action],
  });
  const action = {
    id: "act-1",
    module: "heinzel",
    operation: "approve-agent-schedule",
    arguments: { session_id: "hz-01", request_id: "req-1", review: binding },
  };

  it("confirms once the terms are re-read and identical, and reports the result", async () => {
    const confirm = vi.fn(() => chat(action));
    answers({
      "/api/heinzel/agent-schedule": { binding, status: "proposed" },
      "/api/system/runner/chat/propose-agent-schedule-review": chat(action),
      "/api/system/runner/chat/confirm": confirm,
    });
    mount();
    await waitFor(() => expect(posted.some((message) => message.type === "needs")).toBe(true));
    const needs = posted.find((message) => message.type === "needs") as { items: { id: string }[] };
    await panel({ decide: { id: needs.items[0]?.id, approve: true } });
    await waitFor(() => expect(posted.some((message) => message.type === "needs-result")).toBe(true));
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(posted.find((message) => message.type === "needs-result")).toMatchObject({ ok: true });
  });

  it("confirms nothing when the terms changed, and says to open the chat", async () => {
    const confirm = vi.fn(() => chat(action));
    answers({
      "/api/heinzel/agent-schedule": { binding: { ...binding, cadence_seconds: 60 }, status: "proposed" },
      "/api/system/runner/chat/propose-agent-schedule-review": chat(action),
      "/api/system/runner/chat/confirm": confirm,
    });
    mount();
    await waitFor(() => expect(posted.some((message) => message.type === "needs")).toBe(true));
    const needs = posted.find((message) => message.type === "needs") as { items: { id: string }[] };
    await panel({ decide: { id: needs.items[0]?.id, approve: true } });
    await waitFor(() => expect(posted.some((message) => message.type === "needs-result")).toBe(true));
    expect(confirm).not.toHaveBeenCalled();
    expect(posted.find((message) => message.type === "needs-result")).toMatchObject({
      ok: false,
      message: "The terms changed. Open the chat to review.",
    });
  });
});

it("is a labelled landmark", async () => {
  answers();
  mount();
  expect(await screen.findByRole("main", { name: "Meetings and calendar" })).toBeInTheDocument();
  expect(within(screen.getByRole("main")).getAllByRole("region").length).toBeGreaterThan(1);
});

describe("never an empty column (owner report of 2026-12-08)", () => {
  it("shows the enabled widgets in their column", async () => {
    answers();
    mount();
    expect(await screen.findByText("Berlin")).toBeInTheDocument();
    expect(screen.queryByText(/Widgets unavailable|not available now/)).toBeNull();
  });

  it("says why when the widget list fails, instead of an empty column", async () => {
    answers({ "/api/system/ui/widgets": Response.json({ detail: "plugin crashed" }, { status: 500 }) });
    mount();
    expect(await screen.findByText(/^Widgets unavailable: /)).toBeInTheDocument();
  });

  it("names the enabled widgets that are not there", async () => {
    answers({ "/api/system/ui/widgets": [] });
    mount();
    expect(await screen.findByText(/not available now: clock:zones/)).toBeInTheDocument();
  });

  it("says why when the meetings never answer, instead of Loading for good", async () => {
    vi.useFakeTimers({ toFake: ["Date", "setTimeout", "clearTimeout", "setInterval", "clearInterval"] });
    vi.setSystemTime(new Date(FIXTURES["now-on-time-then"]?.now as string));
    answers({
      "/api/org/meetings": (request: Request) =>
        new Promise((_, reject) =>
          request.signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError"))),
        ),
    });
    mount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(21_000);
    });
    expect(screen.getByText("Meetings unavailable: Heinzel did not answer in time. Trying again.")).toBeInTheDocument();
  });
});

function Throws({ error }: { error: Error }): never {
  throw error;
}

// Owner report of 2026-12-08 (0.9.77, "The calendar and widgets did not draw"): one exception while rendering, after
// the page said ready, unmounted the whole page, and the host could only say that nothing drew.
describe("a part that fails while drawing", () => {
  it("keeps the other parts and names the failed one when the week comes without events", async () => {
    answers({ "/api/org/calendar": { ...week, events: null } });
    mount();
    expect(await screen.findByRole("region", { name: /^Now/ })).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "World clock" })).toBeInTheDocument();
    expect(posted.filter((message) => message.type === "failed")).toEqual([]);
  });

  it("says which part failed and why, in that part's place", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    render(
      <MenuBarBoundary name="Calendar">
        <Throws error={new TypeError("null is not an object")} />
      </MenuBarBoundary>,
    );
    expect(screen.getByRole("region", { name: "Calendar" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Calendar could not be shown: TypeError: null is not an object",
    );
    expect(posted.filter((message) => message.type === "failed")).toEqual([]);
  });

  it("tells the host when the whole page fails, so its card names the error", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const { container } = render(
      <MenuBarBoundary name="Heinzel" report main>
        <Throws error={new Error("boom")} />
      </MenuBarBoundary>,
    );
    expect(container.querySelector("main section[data-failed]")).not.toBeNull();
    expect(posted.filter((message) => message.type === "failed")).toEqual([{ type: "failed", message: "Error: boom" }]);
  });
});
