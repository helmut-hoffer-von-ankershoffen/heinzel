// "I need two more, and retire Anton", said to Pip: each of them below that answer, with its face, its Undo and the way
// to its page (ADR 0220). Everything in here is made up.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";
import { posted, renderPage } from "@/test/heinzelPage";
import { heinzelJobs, pip, unsaid } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import type { HeinzelChange, HeinzelChanges } from "./changes";
import { TurnChanges } from "./TurnChanges";

type One = HeinzelChanges["elsewhere"][number];
const pia = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAX";
const anton = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAY";
const one = (more: Partial<One> = {}): One => ({
  turn_id: "turn-1",
  session_id: pia,
  name: "Pia",
  look: { ...unsaid, age: "grown", beard: "none", hat: "green", shirt: "teal", build: "regular", accessories: [] },
  did: "made",
  retired: false,
  changes: [],
  ...more,
});
const later: HeinzelChange = {
  change_id: "change-9",
  at: "2026-03-04T06:25:00Z",
  by: "person",
  asked: false,
  after_reading: false,
  why: "",
  turn_id: null,
  through: "Pip",
  kind: "changed",
  job_id: "job-time",
  entry_id: null,
  title: "The time",
  line: "“The time”: runs every 2 hours",
  parts: [{ what: "when", was: "every hour", now: "every 2 hours" }],
  undoes: [],
  undone: false,
  undo: { also: [], result: [{ what: "when", was: "every 2 hours", now: "every hour" }] },
  no_undo: "",
};

/** hz, in which a press on retire and restore counts at once. */
function hz(...all: One[]) {
  let now = all;
  const come = (retired: boolean) => async (request: Request) => {
    const { session_id } = (await request.clone().json()) as { session_id: string };
    now = now.map((each) => (each.session_id === session_id ? { ...each, retired } : each));
    return {};
  };
  let anton_ = [later];
  const { calls } = mockApi({
    "/api/heinzel/jobs": heinzelJobs(),
    "/api/heinzel/changes": (request: Request) =>
      request.url.includes(anton)
        ? { session_id: anton, changes: anton_, more: false, elsewhere: [] }
        : { session_id: pip, changes: [], more: false, elsewhere: now },
    "/api/heinzel/retire": come(true),
    "/api/heinzel/restore": come(false),
    "/api/heinzel/undo-change": () => {
      anton_ = [{ ...later, undone: true, undo: null }];
      return { session_id: anton, changes: anton_, more: false, elsewhere: [] };
    },
  });
  renderPage(<TurnChanges sessionId={pip} turnId="turn-1" />, `/heinzel/${pip}`);
  return calls;
}

beforeEach(() => sessionStorage.setItem("hz.token", "test-token"));

it("shows each new Heinzel of this answer, and Undo sends that one away and brings it back", async () => {
  const calls = hz(one(), one({ session_id: anton, name: "Otto" }), one({ name: "Eve", turn_id: "turn-0" }));
  const [row, other, ...more] = await screen.findAllByRole("listitem");
  expect(more).toHaveLength(0);
  if (!row || !other) throw new Error("Two rows are missing.");
  await expectAccessible(row);
  expect(within(other).getByText("Otto")).toBeVisible();
  await userEvent.click(within(row).getByRole("button", { name: "Undo: retire Pia" }));
  expect(await within(row).findByText("Pia is retired")).toBeVisible();
  expect(await posted(calls, "/heinzel/retire")[0]?.json()).toMatchObject({ session_id: pia });
  expect(within(other).getByRole("button", { name: "Undo: retire Otto" })).toBeEnabled();
  await userEvent.click(within(row).getByRole("button", { name: "Bring Pia back" }));
  expect(await within(row).findByRole("button", { name: "Undo: retire Pia" })).toBeEnabled();
});

it("brings back one that was retired here, and says that its jobs wait", async () => {
  const calls = hz(one({ session_id: anton, name: "Anton", did: "retired", retired: true }));
  await userEvent.click(await screen.findByRole("button", { name: "Bring Anton back" }));
  expect(await screen.findByText("Anton is back")).toBeVisible();
  expect(screen.getByText("Its jobs stay paused until you start them.")).toBeVisible();
  expect(posted(calls, "/heinzel/restore")).toHaveLength(1);
});

it("takes a change of another one back, on that one's own list", async () => {
  const calls = hz(one({ session_id: anton, name: "Anton", did: "changed", changes: ["change-9"] }));
  await userEvent.click(await screen.findByRole("button", { name: /^Undo: “The time”/ }));
  expect(await screen.findByText("Undone")).toBeVisible();
  await waitFor(() => expect(posted(calls, "/undo-change")).toHaveLength(1));
  expect(await posted(calls, "/undo-change")[0]?.json()).toMatchObject({ session_id: anton, change_id: "change-9" });
});
