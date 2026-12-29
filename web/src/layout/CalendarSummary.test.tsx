import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { expectAccessible, mockApi } from "@/test/render";
import { CalendarSummary, type SummaryEvent } from "./CalendarSummary";

const NOW = Date.parse("2026-12-09T11:00:00Z");
const ROOMS = "Lisbon-5-5.10 Room-X (7) [ZOOM Room], Porto-2-2.04 Room-Y (9) [ZOOM Room]";

afterEach(() => vi.restoreAllMocks());

function show(upcoming: SummaryEvent) {
  mockApi({ "/api/org/calendar": { events: [] } });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <CalendarSummary
        model={{ kind: "free", level: "calm", minutes: 5 } as never}
        active={null}
        upcoming={upcoming}
        now={NOW}
        clock={(iso) => iso.slice(11, 16)}
      />
    </QueryClientProvider>,
  );
  return within(screen.getByRole("region", { name: "Next" }));
}

it("shows hz's short place line under the next meeting, the full location in its tooltip and for screen readers", () => {
  const next = show({
    title: "Planning",
    start: "2026-12-09T11:05:00Z",
    end: "2026-12-09T11:35:00Z",
    location: ROOMS,
    where: "Porto-2-2.04 Room-Y +1",
  });
  const line = next.getByText("Porto-2-2.04 Room-Y +1").closest("p") as HTMLElement;
  expect(line).toHaveAttribute("title", ROOMS);
  expect(line).toHaveClass("truncate");
  expect(next.getByText(`Location: ${ROOMS}`)).toHaveClass("sr-only");
});

it("shows an online-only meeting's service", () => {
  const next = show({ title: "Sync", start: "2026-12-09T11:05:00Z", end: "2026-12-09T11:35:00Z", where: "Zoom" });
  expect(next.getByText("Zoom")).toBeInTheDocument();
});

it("shows no place line for a meeting without a place", () => {
  const next = show({ title: "Sync", start: "2026-12-09T11:05:00Z", end: "2026-12-09T11:35:00Z" });
  expect(next.queryByText(/^Location:/)).toBeNull();
});

const at = (minutes: number) => new Date(NOW + minutes * 60_000).toISOString();
const meeting = (title: string, start: number, response: SummaryEvent["response"], length = 30): SummaryEvent => ({
  id: title,
  title,
  start: at(start),
  end: at(start + length),
  response,
});

async function summary(
  events: SummaryEvent[],
  props: Partial<Omit<React.ComponentProps<typeof CalendarSummary>, "model" | "now" | "clock">> = {},
) {
  mockApi({ "/api/org/calendar": { events } });
  const { container } = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <CalendarSummary
        model={{ kind: "free", level: "calm", minutes: 5 } as never}
        active={null}
        upcoming={meeting("Planning", 5, "accepted")}
        now={NOW}
        clock={(iso) => iso.slice(11, 16)}
        {...props}
      />
    </QueryClientProvider>,
  );
  const lines = async () =>
    within(await screen.findByRole("region", { name: "Then" }))
      .getAllByRole("listitem")
      .map((line) => line.textContent?.replace(/^\S+–\S+?(?=[A-Z])/, "").trim());
  return { container, lines };
}

describe("my answer in the summary", () => {
  it("leaves a declined meeting out of Then and gives every open one its mark and word", async () => {
    const { container, lines } = await summary([
      meeting("Planning", 5, "accepted"),
      meeting("No thanks", 60, "declined"),
      meeting("Perhaps", 90, "tentative"),
      meeting("Open question", 120, "pending"),
      meeting("Agreed", 150, "accepted"),
      meeting("My own", 180, null),
    ]);
    expect(await lines()).toEqual(["Perhaps ?Maybe", "Open question Not answered", "Agreed", "My own"]);
    expect([...container.querySelectorAll("[data-answer]")].map((mark) => mark.getAttribute("data-answer"))).toEqual([
      "maybe",
      "asked",
    ]);
    await expectAccessible(container);
  });

  it("still has twelve lines when declined ones stood among the first twelve", async () => {
    const events = Array.from({ length: 16 }, (_, index) =>
      meeting(`Meeting ${index}`, 40 + index * 30, index === 1 || index === 4 ? "declined" : "accepted"),
    );
    const { lines } = await summary(events);
    const shown = await lines();
    expect(shown).toHaveLength(12);
    expect(shown.at(-1)).toBe("Meeting 13");
    expect(shown).not.toContain("Meeting 1");
  });

  it.each([
    ["tentative", "Maybe"],
    ["pending", "Not answered"],
  ] as const)("says in Now and Next that a meeting is %s", async (response, word) => {
    await summary([], { active: meeting("Standup", -5, response), upcoming: meeting("Review", 30, response) });
    expect(within(screen.getByRole("region", { name: "Now" })).getByText(word)).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Next" })).getByText(word)).toBeInTheDocument();
  });

  it.each(["accepted", null] as const)("marks nothing in Now and Next for %s", async (response) => {
    const { container } = await summary([], {
      active: meeting("Standup", -5, response),
      upcoming: meeting("Review", 30, response),
    });
    expect(container.querySelector("[data-answer]")).toBeNull();
  });

  it("says overlaps against a meeting that is mine or open, never because of a declined one", async () => {
    const other = meeting("Other", 20, "accepted");
    const said = async (response: SummaryEvent["response"]) => {
      const { lines } = await summary([other], { upcoming: meeting("Planning", 5, response) });
      const [line] = await lines();
      cleanup();
      return line;
    };
    expect(await said("accepted")).toBe("Other · overlaps");
    expect(await said("tentative")).toBe("Other · overlaps");
    expect(await said("declined")).toBe("Other");
  });

  it("shows the open meeting before the next one once, with its word, and how many more wait", async () => {
    const open = meeting("Supplier review", 5, "pending");
    const { lines } = await summary([open, meeting("Later", 60, "pending")], {
      upcoming: meeting("Planning", 10, "accepted"),
      asked: open,
      unanswered: 2,
    });
    const own = screen.getByRole("region", { name: "Your answer" });
    expect(own).toHaveTextContent("11:05–11:35Supplier review Not answered");
    expect(own).toHaveTextContent("2 not answered");
    expect(await lines()).toEqual(["Later Not answered"]);
  });

  it.each(["tentative", "pending"] as const)("names every open meeting before the next one (%s)", async (answer) => {
    const [first, second] = [meeting("First", 10, "pending"), meeting("Second", 20, answer)];
    const next = meeting("Planning", 60, "accepted");
    const { lines } = await summary(
      [
        meeting("Over", -40, "pending"),
        first,
        meeting("No thanks", 15, "declined"),
        second,
        next,
        meeting("Later", 120, "pending"),
      ],
      { upcoming: next, asked: first, unanswered: answer === "pending" ? 2 : 1 },
    );
    expect(await lines()).toEqual(["Later Not answered"]);
    const open = within(screen.getByRole("region", { name: "Your answer" }));
    expect(open.getByText(/First/)).toHaveTextContent("Not answered");
    expect(open.getByText(/Second/)).toHaveTextContent(answer === "pending" ? "Not answered" : "Maybe");
    expect(open.queryByText(/Over|No thanks|Later|2 not/)).toBeNull();
  });

  it("says no number that the one line already tells, and nothing once the meeting is over", async () => {
    await summary([], { asked: meeting("Supplier review", 5, "pending"), unanswered: 1 });
    expect(screen.getByRole("region", { name: "Your answer" })).not.toHaveTextContent("1 not answered");
    cleanup();
    await summary([], { asked: meeting("Supplier review", -40, "tentative") });
    expect(screen.queryByRole("region", { name: "Your answer" })).toBeNull();
  });

  it("goes on with what follows an open meeting when nothing is accepted", async () => {
    const open = meeting("Supplier review", 5, "tentative");
    const { lines } = await summary([open, meeting("Perhaps", 60, "tentative")], { upcoming: null, asked: open });
    expect(screen.getByRole("region", { name: "Next" })).toHaveTextContent("None through tomorrow");
    expect(await lines()).toEqual(["Perhaps ?Maybe"]);
  });
});
