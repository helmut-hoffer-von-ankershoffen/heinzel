import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { mockApi } from "@/test/render";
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
