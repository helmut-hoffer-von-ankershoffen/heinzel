import { readFileSync } from "node:fs";
import { join } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { eventStream, expectAccessible, mockApi } from "@/test/render";
import copies from "../../../tests/fixtures/calendar/copies-across-calendars.json";
import shared from "../../../tests/fixtures/calendar/working-location-week.json";
import { DayWeek, type useWeek, type Week } from "./DayWeek";
import { dayPlaces, placeOf, placeText } from "./WorkingLocation";

// The week the server's tests pin: a location of each type, the office one from two calendars, colored rows.
const css = readFileSync(join(process.cwd(), "src/index.css"), "utf8");
const FIXTURE = shared.week as unknown as Week;
const NOW = Date.parse("2026-11-16T08:00:00Z");

function show(week: Week) {
  const query = { data: week, isPending: false, isError: false } as unknown as ReturnType<typeof useWeek>;
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DayWeek
        week={query}
        offset={0}
        setOffset={vi.fn()}
        now={NOW}
        view="week"
        setView={vi.fn()}
        paging={false}
        onSelect={vi.fn()}
      />
    </QueryClientProvider>,
  );
}

const day = (name: RegExp) => screen.getByRole("region", { name });

beforeEach(() => {
  sessionStorage.setItem("hz.token", "test");
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("working location", () => {
  it("is a marker in the day header, once per place, and never an event row", async () => {
    const view = show({ ...FIXTURE, working_location_editable: false });
    const tuesday = day(/17 Nov/);
    const markers = tuesday.querySelectorAll("[data-place]");
    expect([...markers].map((m) => [m.getAttribute("data-place"), m.textContent])).toEqual([
      ["office", "Working location: Berlin-Germany (Office)"],
    ]);
    expect(within(tuesday).queryByText("All day")).toBeNull();
    expect(day(/16 Nov/).querySelector("[data-place]")?.textContent).toBe("Working location: Home");
    expect(day(/18 Nov/).querySelector("[data-place]")?.textContent).toBe("Working location: City library");
    expect(screen.queryByRole("button", { name: /working location/i })).toBeNull();
    await expectAccessible(view.container);
  });

  it("falls back to the title for a connector that sends no structured place", () => {
    const event = { id: "x", title: "Office · Berlin", start: "", end: "", all_day: true };
    expect(placeOf({ ...event, kind: "working_location" })).toEqual({ type: "custom", label: "Office · Berlin" });
    expect(placeText({ type: "office", label: null })).toBe("Office");
    expect(
      dayPlaces([
        { event: { ...event, kind: "working_location" }, edge: "only" },
        { event: { ...event, kind: "working_location", id: "y" }, edge: "only" },
        { event: { ...event, kind: "default" }, edge: "only" },
      ]),
    ).toHaveLength(1);
  });

  it("shows two segments of one day in the header, the later one with its start", () => {
    // The user's own calendar in the shared fixture: home in the morning, the office from 13:00.
    const own = copies.events["own@example.com"].filter((e) => e.kind === "working_location");
    const events = own.map((e) => ({ ...e, all_day: false }));
    show({
      ...FIXTURE,
      timezone: copies.timezone,
      since: "2026-12-07T00:00:00+01:00",
      until: "2026-12-14T00:00:00+01:00",
      working_location_editable: false,
      events,
    } as unknown as Week);
    const wednesday = day(/9 Dec/);
    expect([...wednesday.querySelectorAll("[data-place]")].map((m) => m.textContent)).toEqual([
      "Working location: Home",
      "Working location: Example Office from 13:00",
    ]);
    expect(within(wednesday).queryByText("All day")).toBeNull();
    expect(within(wednesday).queryByRole("listitem")).toBeNull();
  });

  it("is edited for one day through the connector when it declares the capability", async () => {
    const { calls } = mockApi({
      "/api/stream/org/calendar-working-location": async (request: Request) =>
        eventStream([], await request.clone().json()),
    });
    const user = userEvent.setup();
    const view = show(FIXTURE);
    await user.click(screen.getByRole("button", { name: /working location for Tue 17 Nov: Berlin-Germany/ }));
    const form = screen.getByRole("form", { name: "Working location for Tue 17 Nov" });
    expect(within(form).getByRole("radio", { name: "Office" })).toBeChecked();
    expect(within(form).getByRole("textbox")).toHaveValue("Berlin-Germany (Office)");
    await expectAccessible(view.container);
    await user.click(within(form).getByRole("radio", { name: "Elsewhere" }));
    await user.clear(within(form).getByRole("textbox"));
    await user.click(within(form).getByRole("button", { name: "Save" }));
    expect(within(form).getByRole("alert")).toHaveTextContent("Name the place you work from.");
    await user.type(within(form).getByRole("textbox"), "Riverside cafe");
    await user.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("form")).toBeNull());
    const sent = calls.filter((call) => new URL(call.url).pathname === "/api/stream/org/calendar-working-location");
    expect(sent).toHaveLength(1);
    expect(await sent[0]?.json()).toEqual({ day: "2026-11-17", type: "custom", label: "Riverside cafe" });
  });

  it("offers to set a place on a day without one, and home sends no label", async () => {
    const { calls } = mockApi({ "/api/stream/org/calendar-working-location": () => eventStream([], {}) });
    const user = userEvent.setup();
    show(FIXTURE);
    await user.click(screen.getByRole("button", { name: "Set your working location for Thu 19 Nov" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    const sent = () =>
      calls.filter((call) => new URL(call.url).pathname === "/api/stream/org/calendar-working-location");
    await waitFor(() => expect(sent()).toHaveLength(1));
    expect(await sent()[0]?.json()).toEqual({ day: "2026-11-19", type: "home", label: null });
  });
});

describe("event colors", () => {
  it("show as a ringed dot with the color's name; an uncolored event keeps its look", () => {
    show(FIXTURE);
    const planning = screen.getByRole("button", { name: /Planning/ });
    expect(within(planning).getByRole("img", { name: "Color: Sage" })).toHaveAttribute("data-color", "#33b679");
    expect(within(screen.getByRole("button", { name: /Lunch/ })).queryByRole("img")).toBeNull();
    // Never the text: the title keeps the theme's own color.
    expect(within(planning).getByText("Planning").getAttribute("style")).toBeNull();
  });

  // The dot's ring is the muted text color: at least 3:1 against every surface in both themes (WCAG 1.4.11), so a
  // color as light or as dark as the page still shows.
  it("rings every color with a token that reads in light and dark", () => {
    const tokens = (block: string) =>
      Object.fromEntries([...block.matchAll(/--color-([a-z-]+):\s*(#[0-9a-f]{6})/g)].map((m) => [m[1], m[2]]));
    const light = tokens(css.slice(css.indexOf("@theme"), css.indexOf(".dark {")));
    const dark = tokens(css.slice(css.indexOf(".dark {")));
    const luminance = (hex: string) => {
      const channel = (i: number) => {
        const c = Number.parseInt(hex.slice(i, i + 2), 16) / 255;
        return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      };
      return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
    };
    const contrast = (a: string, b: string) => {
      const [x, y] = [luminance(a), luminance(b)];
      return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
    };
    for (const theme of [light, dark])
      for (const surface of ["background", "card", "accent"])
        expect(contrast(theme["muted-foreground"], theme[surface])).toBeGreaterThanOrEqual(3);
  });
});
