// The last night of a Heinzel on its page: one line, what it did a press away, and Undo for each thing (ADR 0223).
// Made-up data: Helga thought back on a day with a choir.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";
import { posted, renderPage } from "@/test/heinzelPage";
import { heinzelJobs, pip, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { LastNight } from "./LastNight";
import type { Night } from "./queries";

const LINE = "Thought back on its day: 1 note joined from several, 1 question to you.";
const JOINED = "“Choir”: took in “Choir hall”; added “The choir sings on Thursdays.”";
const RULE = "Asks you: shall “Always write times as 19:30.” hold from now on?";
const change = (more: Partial<Night["changes"][number]>): Night["changes"][number] => ({
  number: 1,
  did: "joined",
  line: JOINED,
  note: "note-1",
  version: 3,
  gone: ["note-2"],
  places: ["p12"],
  before: [],
  after: [],
  undone: false,
  ...more,
});
const night = (more: Partial<Night> = {}): Night => ({
  night: "night-0123456789abcdef01234567",
  at: "2026-03-04T02:25:00Z",
  line: LINE,
  in_the_way: 0,
  day: "You told of the choir and its new day.",
  days: [{ day: "2026-03-03", text: "You told of the choir and its new day.", places: ["p12"] }],
  life: [],
  changes: [change({}), change({ number: 2, did: "asked", line: RULE, note: null, version: null, gone: [] })],
  looked_at: 14,
  left_out: 1,
  too_much: 0,
  refused: 0,
  requests: 3,
  cost_usd: 0.0021,
  problem: "",
  ...more,
});

/** hz as it keeps the nights: Undo answers with them as they stand now. */
function hz(...nights: Night[]) {
  let now = nights;
  const answer = () => ({ session_id: pip, nights: now });
  return {
    "/api/heinzel/jobs": heinzelJobs({ jobs: [view()] }),
    "/api/heinzel/dreams": answer,
    "/api/heinzel/undo-dream": async (request: Request) => {
      const { number } = (await request.clone().json()) as { number: number };
      now = now.map((each) => ({
        ...each,
        changes: each.changes.map((one) => (one.number === number ? { ...one, undone: true } : one)),
      }));
      return answer();
    },
  };
}
const show = (answers: Record<string, unknown>) => ({
  ...mockApi(answers),
  ...renderPage(<LastNight sessionId={pip} />),
});

beforeEach(() => {
  localStorage.clear();
  sessionStorage.setItem("hz.token", "test-token");
});

it("says the night in one line, and opens to what it did, read and cost", async () => {
  const { container } = show(hz(night()));
  await userEvent.click(await screen.findByText(LINE));
  expect(screen.getByText(JOINED)).toBeVisible();
  expect(screen.getByText("You told of the choir and its new day.")).toBeVisible();
  expect(
    screen.getByText(
      "It read 14 messages of the day. It left out 1 that may hold your data or a stranger’s words. It cost less than 1 cent.",
    ),
  ).toBeVisible();
  await expectAccessible(container);
});

it("shows nothing before the first night", async () => {
  const { calls } = show(hz());
  await waitFor(() => expect(calls.some(({ url }) => url.includes("/dreams"))).toBe(true));
  expect(screen.queryByRole("heading")).toBeNull();
});

it("takes one thing back, and leaves a question to its card", async () => {
  const { calls } = show(hz(night()));
  await userEvent.click(await screen.findByText(LINE));
  const [joined, asked] = screen.getAllByRole("listitem") as [HTMLElement, HTMLElement];
  expect(asked).toHaveTextContent("It waits for your answer in the chat.");
  expect(within(asked).queryByRole("button")).toBeNull();
  await userEvent.click(within(joined).getByRole("button", { name: `Undo: ${JOINED}` }));
  await waitFor(() => expect(joined).toHaveTextContent("Undone"));
  expect(await posted(calls, "/undo-dream")[0]?.json()).toEqual({ session_id: pip, night: night().night, number: 1 });
});

it("says hz's reason when somebody wrote in the note since", async () => {
  const refused = { status: 400, body: { error: "“Choir” was changed since" } };
  show({ ...hz(night()), "/api/heinzel/undo-dream": refused });
  await userEvent.click(await screen.findByText(LINE));
  await userEvent.click(screen.getByRole("button", { name: /^Undo/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("“Choir” was changed since");
});
