import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { openText } from "@/layout/calendarModel";
import { eventStream, expectAccessible, mockApi } from "@/test/render";
import { AnswerButtons, lookOf, settled } from "./answer";
import { DayWeek, useWeek } from "./DayWeek";
import { EventDetail } from "./EventDetail";
import { FIXTURES } from "./fixtures";
import { MeetingCards } from "./MeetingCards";
import type { CardEvent } from "./meetings";

const NOW = Date.parse("2026-12-07T09:00:00Z");
const event = (title: string, hour: number, response: CardEvent["response"]): CardEvent => ({
  id: title,
  title,
  start: `2026-12-07T${String(hour).padStart(2, "0")}:00:00Z`,
  end: `2026-12-07T${String(hour).padStart(2, "0")}:15:00Z`,
  all_day: false,
  response,
});
/** What stood on the card at the click: an invitation that moved since is not answered. */
const SEEN = { start: Date.parse("2026-12-07T11:00:00Z") / 1000, end: Date.parse("2026-12-07T11:15:00Z") / 1000 };
const WEEK = {
  timezone: "UTC",
  since: "2026-12-07T00:00:00Z",
  until: "2026-12-14T00:00:00Z",
  events: [
    event("No thanks", 10, "declined"),
    event("Open question", 11, "pending"),
    event("Perhaps", 12, "tentative"),
    event("Agreed", 13, "accepted"),
    event("My own", 14, null),
  ],
  problem: null,
  fix: null,
};

const wrap = (ui: React.ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      {ui}
    </QueryClientProvider>,
  );

function List() {
  return (
    <DayWeek
      week={useWeek(0)}
      offset={0}
      setOffset={() => undefined}
      now={NOW}
      view="today"
      setView={() => undefined}
      paging={false}
      onSelect={() => undefined}
    />
  );
}

beforeEach(() => {
  sessionStorage.setItem("hz.token", "test");
  localStorage.clear();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("my answer in the day", () => {
  it("draws each answer with its own shape and word, and hides declined until it is switched on", async () => {
    mockApi({ "/api/org/calendar": WEEK });
    const { container } = wrap(<List />);
    const row = (name: string) => screen.getByRole("button", { name: new RegExp(name) });
    await screen.findByText("Agreed");
    expect(row("Agreed")).toHaveAttribute("data-look", "settled");
    expect(row("My own")).toHaveAttribute("data-look", "settled");
    expect(row("Perhaps")).toHaveAccessibleName(/Maybe/);
    expect(row("Open question")).toHaveAccessibleName(/Not answered/);
    expect(new Set(["Agreed", "Perhaps", "Open question"].map((name) => row(name).className)).size).toBe(3);
    expect(screen.queryByText("No thanks")).not.toBeInTheDocument();
    const next = screen.getByText("in 4 h");
    expect(row("Agreed")).toContainElement(next);
    await userEvent.setup().click(screen.getByRole("checkbox", { name: "Show declined (1)" }));
    expect(screen.getByText("No thanks")).toHaveClass("line-through");
    expect(row("No thanks")).toHaveAccessibleName(/Declined/);
    expect(row("Agreed")).toContainElement(screen.getByText("in 4 h"));
    await expectAccessible(container);
  });

  it("counts only what is accepted or my own as settled", () => {
    expect(WEEK.events.filter(settled).map((item) => item.title)).toEqual(["Agreed", "My own"]);
    expect(lookOf({})).toBe("settled");
  });
});

describe("the answer buttons", () => {
  const buttons = (response: "pending" | "tentative" | "accepted") => {
    const { unmount } = wrap(<AnswerButtons event={event("Budget", 12, response)} />);
    const filled = screen
      .getAllByRole("button")
      .filter((button) => /\bbg-(foreground|primary)\b/.test(button.className));
    const given = screen.getAllByRole("button").filter((button) => button.getAttribute("aria-current") === "true");
    const names = { filled: filled.map((b) => b.textContent), given: given.map((b) => b.textContent) };
    unmount();
    return names;
  };

  it("fills only the one to press; the answer already given has another look", () => {
    expect(buttons("pending")).toEqual({ filled: ["Accept"], given: [] });
    expect(buttons("tentative")).toEqual({ filled: [], given: ["Maybe"] });
    expect(buttons("accepted")).toEqual({ filled: [], given: ["Accept"] });
  });
});

describe("an unanswered invitation on the cards", () => {
  it("stands before the next meeting under its own name, with its answers first", async () => {
    const answer = FIXTURES["asked-before-next"];
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(answer?.now as string));
    mockApi({ "/api/org/meetings": answer });
    wrap(<MeetingCards variant="window" />);
    const asked = await screen.findByRole("region", { name: "Not answered · in 6 min" });
    expect(within(asked).getByText("Supplier review")).toBeInTheDocument();
    expect(within(asked).getByRole("button", { name: "Accept" })).toBeInTheDocument();
    expect(within(asked).getByRole("button", { name: "Maybe" })).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: /^Next/ })).getByText("Quarterly planning")).toBeInTheDocument();
  });

  it("is named in the footer's words, never as the next one", () => {
    const agenda = { current: null, next: null, problem: null, asked: event("Open question", 11, "pending") };
    expect(openText(agenda, NOW)).toBe("not answered: Open question in 2 h");
    expect(openText({ ...agenda, asked: event("Perhaps", 12, "tentative") }, NOW)).toBe("maybe: Perhaps in 3 h");
    expect(openText({ ...agenda, asked: null }, NOW)).toBeNull();
  });
});

describe("answering", () => {
  it("answers from the details with one click and shows what the calendar took", async () => {
    const sent: unknown[] = [];
    mockApi({
      "/api/stream/org/calendar-answer": async (request: Request) => {
        sent.push(await request.clone().json());
        return eventStream([]);
      },
    });
    const onAnswered = vi.fn();
    wrap(
      <EventDetail
        event={event("Open question", 11, "pending")}
        zone="UTC"
        onClose={() => undefined}
        answerable
        onAnswered={onAnswered}
      />,
    );
    await userEvent.setup().click(screen.getByRole("button", { name: "Maybe" }));
    await waitFor(() => expect(onAnswered).toHaveBeenCalledWith(expect.objectContaining({ response: "tentative" })));
    expect(sent).toEqual([{ event: "Open question", response: "tentative", confirmed: false, ...SEEN }]);
  });

  it("shows what the organizer gets before it declines, and declines only on the second click", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    mockApi({
      "/api/stream/org/calendar-answer": async (request: Request) => {
        sent.push(await request.clone().json());
        return eventStream([]);
      },
    });
    wrap(<AnswerButtons event={event("Open question", 11, "pending")} />);
    await user.click(screen.getByRole("button", { name: "Decline…" }));
    const preview = screen.getByRole("group", { name: "Decline Open question" });
    expect(within(preview).getByText(/No message is sent/)).toBeInTheDocument();
    await user.click(within(preview).getByRole("button", { name: "Not now" }));
    expect(screen.queryByRole("group", { name: "Decline Open question" })).not.toBeInTheDocument();
    expect(sent).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Decline…" }));
    await user.click(screen.getByRole("button", { name: "Decline" }));
    await waitFor(() =>
      expect(sent).toEqual([{ event: "Open question", response: "declined", confirmed: true, ...SEEN }]),
    );
  });

  it("never calls an answer that may have gone out not answered, and closes its Decline", async () => {
    const user = userEvent.setup();
    const maybe = "Your answer may have gone out. Look in your calendar before you answer again.";
    const failed = `event: error\ndata: ${JSON.stringify({ error: maybe, code: "unsure" })}\n\n`;
    mockApi({
      "/api/stream/org/calendar-answer": () =>
        new Response(failed, { headers: { "Content-Type": "text/event-stream" } }),
    });
    wrap(<AnswerButtons event={event("Open question", 11, "pending")} />);
    await user.click(screen.getByRole("button", { name: "Decline…" }));
    await user.click(screen.getByRole("button", { name: "Decline" }));
    expect(await screen.findByText(maybe)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Decline" })).not.toBeInTheDocument();
  });

  it("shows the new time of one that moved, and answers only for that one", async () => {
    const user = userEvent.setup();
    const sent: Record<string, unknown>[] = [];
    const now = { start: SEEN.start + 86_400, end: SEEN.end + 86_400 };
    mockApi({
      "/api/stream/org/calendar-answer": async (request: Request) => {
        sent.push((await request.clone().json()) as Record<string, unknown>);
        const said = { event: "e", response: "accepted", written: sent.length > 1, checked: true };
        return eventStream([], sent.length > 1 ? said : { ...said, moved: now });
      },
    });
    const onAnswered = vi.fn();
    wrap(<AnswerButtons event={event("Open question", 11, "pending")} onAnswered={onAnswered} zone="UTC" />);
    await user.click(screen.getByRole("button", { name: "Accept" }));
    expect(await screen.findByText(/^It moved to .*11:00.*Nothing was answered yet/)).toBeInTheDocument();
    expect(onAnswered).toHaveBeenLastCalledWith(
      expect.objectContaining({ response: "pending", start: new Date(now.start * 1000).toISOString() }),
    );
    await user.click(screen.getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(onAnswered).toHaveBeenLastCalledWith(expect.objectContaining({ response: "accepted" })));
    expect(sent.map(({ start, end }) => ({ start, end }))).toEqual([SEEN, now]);
    expect(screen.queryByText(/^It moved to/)).not.toBeInTheDocument();
  });

  it("says when the time could not be checked", async () => {
    const said = { event: "e", response: "accepted", written: true, checked: false };
    mockApi({ "/api/stream/org/calendar-answer": () => eventStream([], said) });
    wrap(<AnswerButtons event={event("Open question", 11, "pending")} />);
    await userEvent.setup().click(screen.getByRole("button", { name: "Accept" }));
    expect(await screen.findByText(/^Your answer went out\. Whether its time/)).toBeInTheDocument();
  });

  it("offers no answer where the calendar takes none, and says when one failed", async () => {
    const { unmount } = wrap(
      <EventDetail event={event("Open question", 11, "pending")} zone="UTC" onClose={() => undefined} />,
    );
    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
    unmount();
    mockApi({ "/api/stream/org/calendar-answer": () => new Response("no", { status: 500 }) });
    wrap(<AnswerButtons event={event("Open question", 11, "pending")} />);
    await userEvent.setup().click(screen.getByRole("button", { name: "Accept" }));
    expect(await screen.findByText(/^Not answered:/)).toBeInTheDocument();
  });
});
