import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { mockApi } from "@/test/render";
import { draw } from "./drawn";
import { left } from "./left";
import { MadeCards } from "./MadeCards";
import { MadeInBar, MadeInMenuBar } from "./MadeInBar";

const card = (id: string, artifact: object = {}) => ({
  artifact: {
    artifact_id: `art-${id}`,
    kind: "widget",
    title: "Random number",
    shows: { kind: "random", low: 1, high: 1_000_000 },
    places: ["today"],
    size: "small",
    order: 0,
    made_at: "2026-12-26T10:00:00Z",
    ...artifact,
  },
  session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV",
  name: "Helmi",
  look: { age: "grown", build: "regular", accessories: [] },
  version: 1,
  saved_at: "2026-12-26T10:00:00Z",
  makes_itself: true,
  after_reading: false,
});

const NOTES = { title: "Our notes", shows: { kind: "notes", view: "count", tag: "", many: 7 } };
let value: { read_at: string; widget: object | null; problem: string };

let made: ReturnType<typeof card>[];
let sent: { path: string; body: unknown }[];

const press = (gone: boolean) => async (request: Request) => {
  sent.push({ path: new URL(request.url).pathname, body: await request.clone().json() });
  if (gone) made = [];
  return { artifacts: made };
};

beforeEach(() => {
  made = [card("00000001")];
  sent = [];
  value = {
    read_at: "2026-12-26T10:00:00Z",
    widget: { kind: "metric", label: "Our notes", value: "12", tone: "neutral" },
    problem: "",
  };
  mockApi({
    "/api/heinzel/artifact-value": () => value,
    "/api/heinzel/artifacts": () => ({ artifacts: made }),
    "/api/heinzel/change-artifact": press(false),
    "/api/heinzel/remove-artifact": press(true),
  });
});

const show = (what: React.ReactNode, address = "/") =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[address]}>{what}</MemoryRouter>
    </QueryClientProvider>,
  );

describe("a widget a Heinzel made", () => {
  it("focuses the matching maker’s widget and reads each maker’s own report", async () => {
    const mine = { ...card("00000001", { title: "Daily report", shows: { kind: "report" } }), makes_itself: false };
    const other = { ...mine, session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW" };
    made = [other, mine];
    const { calls } = mockApi({
      "/api/heinzel/artifacts": () => ({ artifacts: made }),
      "/api/heinzel/artifact-value": (request: Request) => ({
        ...value,
        widget: {
          kind: "metric",
          label: "Daily report",
          tone: "neutral",
          value:
            new URL(request.url).searchParams.get("session_id") === mine.session_id ? "My figures" : "Other figures",
        },
      }),
    });
    const { container } = show(<MadeCards />, `/?maker=${mine.session_id}&widget=art-00000001`);
    await waitFor(() => expect(container.querySelectorAll("[data-made]")).toHaveLength(2));
    const rows = container.querySelectorAll("[data-made]");
    await waitFor(() => {
      expect(rows[0]).toHaveTextContent("Other figures");
      expect(rows[1]).toHaveTextContent("My figures");
    });
    expect(
      calls
        .filter((call) => new URL(call.url).pathname.endsWith("/artifact-value"))
        .map((call) => new URL(call.url).searchParams.get("session_id"))
        .sort(),
    ).toEqual([mine.session_id, other.session_id].sort());
    expect(rows[0]).not.toHaveAttribute("aria-current");
    expect(rows[1]).toHaveFocus();
    expect(rows[1]).toHaveAttribute("aria-current", "true");
    expect(calls.every((call) => call.method === "GET")).toBe(true);
  });

  it("reports a missing widget without matching another Heinzel by ID alone", async () => {
    const { container } = show(<MadeCards />, "/?maker=another&widget=art-00000001");
    expect(await screen.findByText("This widget is unavailable on Today.")).toBeVisible();
    expect(container.querySelector("[aria-current]")).toBeNull();
    expect(sent).toHaveLength(0);
  });
  it("shows a number, and another one at a press", async () => {
    show(<MadeCards />);
    const number = await screen.findByRole("button", { name: /Press for another number/ });
    const first = number.textContent;
    await userEvent.click(number);
    expect(number.textContent).not.toBe(first);
    expect(screen.getByText("by Helmi")).toBeVisible();
  });

  it("says that its words may be somebody else's, and shows them as words", async () => {
    made = [{ ...card("00000009", { title: "<img src=x onerror=alert(1)> **Hi**" }), after_reading: true }];
    const { container } = show(<MadeCards />);
    expect(await screen.findByText("by Helmi, may hold words of others")).toBeVisible();
    expect(screen.getByRole("heading")).toHaveTextContent("<img src=x onerror=alert(1)> **Hi**");
    expect(container.querySelector("img, script, a, strong")).toBeNull();
  });

  it("shows the same number in the top bar as on Today", async () => {
    made = [card("00000002", { places: ["today", "top"] })];
    show(
      <>
        <MadeCards />
        <MadeInBar />
      </>,
    );
    const number = await screen.findByRole("button", { name: /Press for another number/ });
    const inBar = screen.getByRole("button", { name: "Random number" });
    expect(inBar).toHaveTextContent(number.textContent ?? "?");
    await userEvent.click(number);
    expect(inBar).toHaveTextContent(number.textContent ?? "?");
  });

  it("is made bigger and taken away from its menu", async () => {
    show(<MadeCards />);
    const menu = await screen.findByRole("button", { name: "Change Random number" });
    await userEvent.click(menu);
    expect(screen.queryByRole("menuitem", { name: "Smaller" })).toBeNull();
    await userEvent.click(screen.getByRole("menuitem", { name: "Bigger" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ path: "/api/heinzel/change-artifact", body: { size: "medium" } });
    await userEvent.click(menu);
    await userEvent.click(screen.getByRole("menuitem", { name: "Take it away" }));
    await waitFor(() => expect(screen.queryByText("Random number")).toBeNull());
  });

  it.each([
    ["on Today", MadeCards, "Change Random number", "menu"],
    ["in the top bar", MadeInBar, "Random number", "dialog"],
  ] as const)("closes what was opened %s with a press outside it", async (_, What, name, role) => {
    if (What === MadeInBar) made = [card("00000001", { places: ["top"] })];
    show(<What />);
    const opener = await screen.findByRole("button", { name });
    await userEvent.click(opener);
    expect(screen.getByRole(role)).toBeVisible();
    await userEvent.click(document.body);
    expect(screen.queryByRole(role)).toBeNull();
    await userEvent.click(opener);
    await userEvent.click(opener);
    expect(screen.queryByRole(role)).toBeNull();
    expect(sent).toHaveLength(0);
  });

  it("goes to the front of its neighbour", async () => {
    made = [card("00000003", { title: "First" }), card("00000004", { title: "Second" })];
    show(<MadeCards />);
    await userEvent.click(await screen.findByRole("button", { name: "Change Second" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Further to the front" }));
    await waitFor(() => expect(sent[0]).toMatchObject({ body: { artifact_id: "art-00000004", order: -1 } }));
  });
});

describe("the figures", () => {
  it("draws every number of the range and none beside it", () => {
    const drawn = new Set(Array.from({ length: 400 }, () => draw(1, 6)));
    expect([...drawn].sort()).toEqual([1, 2, 3, 4, 5, 6]);
  });

  it("says what is left in the two parts that matter", () => {
    const now = new Date("2026-12-26T12:00:00Z");
    expect(left("2027-01-01T00:00:00Z", now)).toBe("5 d 12 h");
    expect(left("2026-12-26T14:03:00Z", now)).toBe("2 h 03 min");
    expect(left("2026-12-26T12:03:05Z", now)).toBe("03:05");
    expect(left("2026-12-26T11:00:00Z", now)).toBe("Now");
  });

  it("shows what hz read, on Today, in the bar and in the menu bar of the Mac", async () => {
    made = [{ ...card("00000005", { ...NOTES, places: ["today", "top"] }), makes_itself: false }];
    show(
      <>
        <MadeCards />
        <MadeInBar />
        <MadeInMenuBar />
      </>,
    );
    await waitFor(() => expect(screen.getAllByText("12")).toHaveLength(3));
    expect(screen.getByRole("list", { name: "From your Heinzels" })).toHaveTextContent("Our notes");
  });

  it("says in one line why nothing can be read", async () => {
    made = [{ ...card("00000006", NOTES), makes_itself: false }];
    value = { ...value, widget: null, problem: "No calendar can be read here" };
    show(<MadeCards />);
    expect(await screen.findByText("No calendar can be read here")).toBeVisible();
    expect(screen.getByRole("heading", { name: "Our notes" })).toBeVisible();
  });

  it("makes its number anew by itself, as often as it was told", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      made = [card("00000007", { every: 10 })];
      show(<MadeCards />);
      const number = await screen.findByRole("button", { name: /Press for another number/ });
      const first = number.textContent;
      act(() => void vi.advanceTimersByTime(10_100));
      expect(number.textContent).not.toBe(first);
    } finally {
      vi.useRealTimers();
    }
  });
});
