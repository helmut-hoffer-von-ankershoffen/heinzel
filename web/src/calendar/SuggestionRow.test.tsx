import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { keys } from "@/api/keys";
import { TurnHands } from "@/heinzel/jobs/TurnHands";
import { CalendarPanel } from "@/layout/CalendarPanel";
import { expectAccessible, mockApi } from "@/test/render";

beforeEach(() => {
  localStorage.setItem("hz.calendar.view", "week");
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-11-04T08:00:00Z") });
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const tax = {
  session_id: "s-larch",
  hand_id: "hand-0123456789ab",
  by: "Larch",
  title: "Tax papers",
  start: "2026-11-05T09:00:00Z",
  end: "2026-11-05T11:00:00Z",
  all_day: false,
  place: "",
  notes: "",
  moves: null,
  why: "Thursday morning is free.",
  guests_told: 0,
  unsure: false,
};
const week = {
  timezone: "Europe/Berlin",
  since: "2026-11-02T00:00:00+01:00",
  until: "2026-11-09T00:00:00+01:00",
  events: [],
  problem: null,
  fix: null,
};

function draw(node: React.ReactNode, answers: Parameters<typeof mockApi>[0]) {
  const requests = mockApi(answers);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const seen = render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...requests, ...seen };
}

const posted = (calls: { method: string; url: string }[], path: string) =>
  calls.filter((call) => call.method === "POST" && new URL(call.url).pathname === path);

it("shows a suggestion under its day as something that is not in the calendar, and takes it with one press", async () => {
  let taken = false;
  const { calls, container } = draw(<CalendarPanel onClose={vi.fn()} />, {
    "/api/org/calendar": () => week,
    "/api/heinzel/calendar-suggestions": () => ({ suggestions: taken ? [] : [tax] }),
    "/api/heinzel/calendar-suggestion-answer": () => {
      taken = true;
      return { suggestions: [] };
    },
  });
  const list = await screen.findByRole("list", { name: "Suggestions for this day" });
  expect(within(list).getByText("Larch suggests this. It is not in your calendar yet.")).toBeInTheDocument();
  expect(list).toHaveTextContent("10:00");
  expect(list).toHaveTextContent("12:00");
  expect(list).toHaveTextContent("Thursday morning is free.");
  expect(list).not.toHaveTextContent("get a mail");
  expect(list.closest("section")).toHaveTextContent("Thu 5 Nov");
  expect(list.querySelector("[data-suggestion]")).toHaveClass("border-dotted");
  await expectAccessible(container);
  await userEvent.click(within(list).getByRole("button", { name: "Take it: Tax papers" }));
  await waitFor(() => expect(screen.queryByText("Tax papers")).not.toBeInTheDocument());
  expect(posted(calls, "/api/heinzel/calendar-suggestion-answer")).toHaveLength(1);
});

it("leads to a suggestion on a day that is not on the screen", async () => {
  localStorage.setItem("hz.calendar.view", "today");
  draw(<CalendarPanel onClose={vi.fn()} />, {
    "/api/org/calendar": () => week,
    "/api/heinzel/calendar-suggestions": () => ({ suggestions: [tax] }),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Suggested for Thu 5 Nov: Tax papers" }));
  expect(await screen.findByRole("button", { name: "No: Tax papers" })).toBeInTheDocument();
});

it("takes back what was done in the calendar below the answer in which it was done", async () => {
  const hand = {
    hand_id: tax.hand_id,
    turn: "t1",
    at: tax.start,
    line: "“Tax papers” is in your calendar",
    state: "done",
    url: "",
    said: true,
    undo: "",
  };
  const other = { ...hand, hand_id: "hand-aaaaaaaaaaaa", turn: "t0", line: "“Gym” was moved" };
  const { calls } = draw(<TurnHands sessionId="s-larch" turnId="t1" />, {
    "/api/heinzel/hands": () => ({ session_id: "s-larch", hands: [hand, other] }),
    "/api/heinzel/hand-undo": () => ({ session_id: "s-larch", hands: [{ ...hand, state: "undone" }, other] }),
  });
  const press = await screen.findByRole("button", { name: /Tax papers/ });
  expect(screen.getAllByRole("button")).toHaveLength(1);
  await userEvent.click(press);
  expect(await screen.findByRole("status")).toBeInTheDocument();
  expect(posted(calls, "/api/heinzel/hand-undo")).toHaveLength(1);
});

it("says before a press that guests get a mail", async () => {
  draw(<CalendarPanel onClose={vi.fn()} />, {
    "/api/org/calendar": () => week,
    "/api/heinzel/calendar-suggestions": () => ({ suggestions: [{ ...tax, moves: "e7", guests_told: 2 }] }),
  });
  const take = await screen.findByRole("button", { name: "Take it: Tax papers" });
  expect(take).toHaveAccessibleDescription("Guests who get a mail when you take it: 2");
  const undo = "Undo sends its guests a mail, too.";
  const hand = {
    hand_id: tax.hand_id,
    turn: "t1",
    at: tax.start,
    line: "Tea",
    state: "done",
    url: "",
    said: true,
    undo,
  };
  draw(<TurnHands sessionId="s-larch" turnId="t1" />, {
    "/api/heinzel/hands": () => ({ session_id: "s-larch", hands: [hand] }),
  });
  expect(await screen.findByRole("button", { name: "Undo: Tea" })).toHaveAccessibleDescription(undo);
});

it("says what the press on a card did, with the way to the file", async () => {
  const hand = { hand_id: tax.hand_id, turn: "t1", at: tax.start, state: "done", said: false, undo: "" };
  const made = { ...hand, line: "Made: “Tax checklist”.", url: "https://docs.example.com/d/1" };
  draw(<TurnHands sessionId="s-larch" turnId="t1" />, {
    "/api/heinzel/hands": () => ({ session_id: "s-larch", hands: [made] }),
  });
  expect(await screen.findByRole("link", { name: `Open: ${made.line}` })).toHaveAttribute("href", made.url);
});

it("shows the notes that would go in, before anything is taken", async () => {
  draw(<CalendarPanel onClose={vi.fn()} />, {
    "/api/org/calendar": () => week,
    "/api/heinzel/calendar-suggestions": () => ({ suggestions: [{ ...tax, notes: "Pay slips\nRent" }] }),
  });
  const list = await screen.findByRole("list", { name: "Suggestions for this day" });
  expect(within(list).getByText(/Pay slips\s+Rent/)).toHaveClass("whitespace-pre-line");
});

it("offers no second press when the calendar answered too late, and says where to look", async () => {
  let pressed = false;
  let removed = false;
  const { calls, container } = draw(<CalendarPanel onClose={vi.fn()} />, {
    "/api/org/calendar": () => week,
    "/api/heinzel/calendar-suggestions": () => ({
      suggestions: removed ? [] : [{ ...tax, guests_told: 1, unsure: pressed }],
    }),
    "/api/heinzel/calendar-suggestion-answer": () => {
      if (pressed) {
        removed = true;
        return { suggestions: [] };
      }
      pressed = true;
      return new Response(JSON.stringify({ detail: "Nobody knows", code: "unsure" }), {
        status: 400,
        headers: { "content-type": "application/json" },
      });
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Take it: Tax papers" }));
  expect(await screen.findByText(/Look there whether it is in it/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Take it: Tax papers" })).not.toBeInTheDocument();
  expect(screen.queryByText(/It is not in your calendar yet/)).not.toBeInTheDocument();
  expect(screen.queryByText(/get a mail/)).not.toBeInTheDocument();
  await expectAccessible(container);
  await userEvent.click(screen.getByRole("button", { name: "Remove this suggestion: Tax papers" }));
  await waitFor(() => expect(screen.queryByText("Tax papers")).not.toBeInTheDocument());
  expect(posted(calls, "/api/heinzel/calendar-suggestion-answer")).toHaveLength(2);
});

/** What an open chat does: an answer that reached out shows what it did, each with its Undo. */
function OpenChat({ reached }: { reached: () => boolean }) {
  const now = useQuery({ queryKey: keys.heinzel.session("s-larch"), queryFn: reached }).data;
  return now ? <TurnHands sessionId="s-larch" turnId="t1" /> : null;
}

it("brings Undo below the answer that suggested it once a suggestion is taken", async () => {
  let taken = false;
  const done = { hand_id: "hand-bbbbbbbbbbbb", turn: "t1", at: tax.start, state: "done", said: false, url: "" };
  const line = "Moved: “Tax papers”.";
  const undo = "Undo sends its guests a mail, too.";
  draw(
    <>
      <CalendarPanel onClose={vi.fn()} />
      <OpenChat reached={() => taken} />
    </>,
    {
      "/api/org/calendar": () => week,
      "/api/heinzel/calendar-suggestions": () => ({ suggestions: taken ? [] : [tax] }),
      "/api/heinzel/hands": () => ({ session_id: "s-larch", hands: [{ ...done, line, undo }] }),
      "/api/heinzel/calendar-suggestion-answer": () => {
        taken = true;
        return { suggestions: [] };
      },
    },
  );
  await userEvent.click(await screen.findByRole("button", { name: "Take it: Tax papers" }));
  expect(await screen.findByRole("button", { name: `Undo: ${line}` })).toHaveAccessibleDescription(undo);
  expect(screen.getByText(line)).toBeInTheDocument();
});
