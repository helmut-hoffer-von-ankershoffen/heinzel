// What came of a card stands under the answer that asked, whoever pressed it and wherever: hz says it, this page draws it.
import { QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, it } from "vitest";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useHeinzelSessions } from "@/api/queries";
import { queryClient } from "@/app/providers";
import { BLUE, RED } from "@/test/changingHeinzel";
import { snapshot } from "@/test/heinzelPage";
import { ask, cardDone, heinzelJobs, lookChange, pip } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { CardResults, saidOf } from "./CardResults";
import { JobAsks } from "./JobAsks";
import type { CardDone, HeinzelJobs } from "./types";

const anton = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAX";
const hat = (more: Partial<CardDone> = {}) =>
  cardDone({ session_id: anton, name: "Anton", look: BLUE, changes: [lookChange()], ...more });

beforeEach(() => {
  sessionStorage.clear();
  sessionStorage.setItem("hz.token", "test-token");
});

const renamed = [lookChange({ parts: [{ what: "name", was: "Anton", now: "Falk" }] })];
const timed = [lookChange({ job_id: "job-1", parts: [{ what: "when", was: "every hour", now: "every day" }] })];
it.each<[string, Partial<CardDone>]>([
  ["Saved: a blue hat.", {}],
  ["Undone: a purple hat again.", { stands: "undone", says: "a purple hat" }],
  ["It was a blue hat. Changed again since.", { stands: "changed" }],
  ["Retired since.", { stands: "gone" }],
  ["Deleted since.", { stands: "deleted" }],
  ["Deleted since.", { did: "made", says: "", changes: [], stands: "deleted" }],
  ["Nothing was changed.", { yes: false, did: "nothing", says: "", changes: [] }],
  ["Nothing was changed.", { did: "nothing", says: "", changes: [] }],
  ["Undone: its name is Anton again.", { stands: "undone", says: "its name is Anton", changes: renamed }],
  [
    "It was saved: its name is Falk. Changed again since.",
    { stands: "changed", says: "its name is Falk", changes: renamed },
  ],
  ["Undone: “The time”: runs every hour.", { stands: "undone", says: "“The time”: runs every hour", changes: timed }],
  ["Changed again since.", { stands: "changed", says: "", changes: [] }],
  ["Undone. The red hat is back.", { kind: "undo", says: "Undone. The red hat is back." }],
  ["Undone", { kind: "undo", says: "" }],
  ["Undone then. Changed again since.", { kind: "undo", says: "", stands: "changed" }],
])("says “%s”", (words, more) => {
  expect(saidOf(hat(more))).toBe(words);
});

/** An hz with a chat of Pip, in which a card about Anton was asked and answered. */
function hz(start: HeinzelJobs) {
  let now = start;
  let look = BLUE;
  let seq = 7;
  let undone: string | null = null;
  const anew = (next: Partial<HeinzelJobs>) => {
    now = { ...now, ...next };
  };
  const { calls } = mockApi({
    "/api/heinzel/session": () => ({
      ...snapshot,
      session_id: pip,
      messages: [{ id: "m2", seq: 2, role: "assistant", text: "One press.", status: "completed", turn_id: "turn-1" }],
    }),
    "/api/heinzel/sessions": () => ({
      sessions: [
        { ...snapshot, session_id: pip, name: "Pip", appearance: RED },
        { ...snapshot, session_id: anton, name: "Anton", appearance: look, last_seq: seq },
      ],
    }),
    "/api/heinzel/jobs": () => (undone ? new Promise(() => {}) : now), // after Undo the answer of the press has to do
    "/api/heinzel/answer-ask": () => {
      anew({ asks: [], done: [hat()] });
      return { ...now, news: null };
    },
    "/api/heinzel/undo-change": () => {
      undone = "change-10";
      const back = lookChange({ change_id: undone, line: "A purple hat", undoes: ["change-9"], undo: null });
      return {
        session_id: anton,
        changes: [back, lookChange({ undone: true, undo: null })],
        more: false,
        elsewhere: [],
        offered: [],
        news: null,
      };
    },
  });
  return {
    calls,
    anew,
    wears: (next: typeof BLUE) => {
      look = next;
      seq += 1;
    },
  };
}

/** One window: the answer with what came of its cards, and the cards that wait below it. */
function Chat({ newest = "1" }: { newest?: string }) {
  const { data } = useQuery({
    queryKey: keys.heinzel.session(pip),
    queryFn: () => unwrap(api.GET("/heinzel/session", { params: { query: { session_id: pip } } })),
  });
  useHeinzelSessions();
  return (
    <>
      <article aria-label="One press.">{data && <CardResults sessionId={pip} turnId="turn-1" />}</article>
      <article aria-label="A later answer">{data && <CardResults sessionId={pip} turnId="turn-2" />}</article>
      <JobAsks sessionId={pip} name="Pip" look={{}} refresh={newest} />
    </>
  );
}
function openWindow() {
  const client = queryClient();
  const view = render(
    <MemoryRouter>
      <QueryClientProvider client={client}>
        <Chat />
      </QueryClientProvider>
    </MemoryRouter>,
  );
  const answer = () => within(view.getByRole("article", { name: "One press." }));
  return { client, ...view, answer };
}
const question = ask({
  access: null,
  why: "",
  other: {
    session_id: anton,
    name: "Anton",
    job: null,
    job_id: null,
    several: false,
    state: null,
    until: null,
    itself: { name: null, role: null, look: BLUE, was_look: RED, looks: "a blue hat" },
    job_is: null,
  },
});

it("stands under its own answer after the press, once, with the keyboard on it, and after a reload", async () => {
  hz(heinzelJobs({ asks: [question] }));
  const { answer, container, unmount } = openWindow();
  await userEvent.click(await screen.findByRole("button", { name: "Change Anton" }));
  expect(await answer().findByText("Saved: a blue hat.")).toBeVisible();
  expect(screen.getAllByText("Saved: a blue hat.")).toHaveLength(1);
  expect(container.querySelector("[data-came-of] svg")).toHaveAttribute("data-hat", "blue");
  await waitFor(() => expect(container.querySelector("[data-came-of]")).toHaveFocus());
  await expectAccessible(container);
  unmount();
  const again = openWindow();
  expect(await again.answer().findByText("Saved: a blue hat.")).toBeVisible();
  expect(again.answer().getByRole("button", { name: /^Undo/ })).toBeEnabled();
  expect(again.answer().getByRole("button", { name: "Open Anton" })).toBeEnabled();
});

it("says the same in a window where nobody pressed, and no more than one Undo for it", async () => {
  hz(heinzelJobs({ done: [hat({ look: null }), hat({ ask_id: "ask-2", turn_id: "turn-2", stands: "undone" })] }));
  const { answer } = openWindow();
  expect(await answer().findByText("Saved: a blue hat.")).toBeVisible();
  const later = within(screen.getByRole("article", { name: "A later answer" }));
  expect(later.getByRole("status")).toHaveTextContent("Undone: a blue hat again.");
  expect(screen.getAllByRole("button", { name: /^Undo/ })).toHaveLength(1);
});

it("says at once that it was undone, with the hat that is there again", async () => {
  hz(heinzelJobs({ done: [hat()] }));
  const { answer, container } = openWindow();
  await userEvent.click(await screen.findByRole("button", { name: /^Undo/ }));
  expect(await answer().findByText("Undone: a purple hat again.")).toBeVisible();
  await waitFor(() => expect(container.querySelector("[data-came-of]")).toHaveFocus());
  expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
});

it("never leaves the words of an earlier hat beside the one that is there now", async () => {
  const { anew, wears } = hz(heinzelJobs({ done: [hat()] }));
  const { answer, client, container } = openWindow();
  expect(await answer().findByText("Saved: a blue hat.")).toBeVisible();
  wears(RED); // in the editor on its page, or on another device
  anew({ done: [hat({ look: RED, stands: "changed" })] });
  await act(() => client.invalidateQueries({ queryKey: keys.heinzel.sessions }));
  expect(await answer().findByText("It was a blue hat. Changed again since.")).toBeVisible();
  expect(container.querySelector("[data-came-of] svg")).toHaveAttribute("data-hat", "red");
  expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
});

it("draws nobody where nobody knows how it looks", async () => {
  const unknown = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAZ";
  hz(heinzelJobs({ asks: [question], done: [hat({ session_id: unknown, name: "Odo", look: null, stands: "gone" })] }));
  const { answer } = openWindow();
  expect(await answer().findByText("Retired since.")).toBeVisible();
  expect(answer().getByRole("region", { name: "Odo" }).querySelector("svg[data-view]")).toBeNull();
  // Nor on the question about it: the face of the one that asks would be the wrong one (`look: null`).
  const card = await screen.findByRole("region", { name: "Change Anton?" });
  expect(within(card).getByRole("heading", { level: 3 }).parentElement?.querySelector("svg")).toBeNull();
});

it.each<[string, Partial<CardDone>]>([
  ["changed", {}],
  ["sent away", { did: "retired", says: "", changes: [] }],
  ["made", { about: "heinzel", did: "made", says: "", changes: [] }],
])("leads nowhere once the one it %s was deleted for good", async (_, more) => {
  const nobody = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAZ";
  hz(heinzelJobs({ done: [hat({ session_id: nobody, name: "Odo", look: null, stands: "deleted", ...more })] }));
  const { answer } = openWindow();
  expect(await answer().findByText("Deleted since.")).toBeVisible();
  expect(answer().getByText("Odo")).toBeVisible();
  expect(answer().queryByRole("button")).toBeNull();
  expect(answer().queryByRole("link")).toBeNull();
  expect(answer().queryByText(/is back|Created/)).toBeNull();
});

it("says after a reload that the press did not reach hz, until it is pressed again", async () => {
  const { calls } = hz(heinzelJobs({ asks: [question] }));
  const answered = globalThis.fetch;
  let away = true;
  globalThis.fetch = ((request: Request) =>
    away && request.url.includes("answer-ask")
      ? Promise.reject(new TypeError("Failed to fetch"))
      : answered(request)) as typeof fetch;
  const { unmount } = openWindow();
  await userEvent.click(await screen.findByRole("button", { name: "Change Anton" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("That did not go through. Try again.");
  unmount();
  away = false;
  const again = openWindow(); // the page loads again with hz
  expect(await screen.findByRole("alert")).toHaveTextContent("Your press did not reach hz. Nothing was changed yet.");
  await userEvent.click(screen.getByRole("button", { name: "Change Anton" }));
  expect(await again.answer().findByText("Saved: a blue hat.")).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(calls.filter(({ url }) => url.includes("answer-ask"))).toHaveLength(1);
  again.unmount();
  openWindow();
  expect(await screen.findByText("Saved: a blue hat.")).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
});
