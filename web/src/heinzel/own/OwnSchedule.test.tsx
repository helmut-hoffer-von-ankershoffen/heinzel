// A Heinzel's own schedule among what it does by itself, on its page: a row for each entry, its words a press away, and pause and remove on each
// (ADR 0206). Made-up data: Helga waits for a washing machine.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { keys } from "@/api/keys";
import { useChatFollowsRuns } from "@/heinzel/jobs/queries";
import type { JobView } from "@/heinzel/jobs/types";
import { Timetable } from "@/heinzel/page/Timetable";
import { posted, renderPage } from "@/test/heinzelPage";
import { heinzelJobs, pip, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { comesSoon, type OwnTime } from "./queries";

const LINE = "Looks whether the washing machine is done, every hour until 18:00 today";
const PAUSED = "Looks whether the washing machine is done, every hour until 18:00 today: paused";
const washing = (more: Partial<OwnTime> = {}): OwnTime => ({
  entry_id: "own-washing",
  line: LINE,
  prompt: "Look whether the washing machine is done. It began at ten.",
  state: "on",
  next_at: "2026-03-04T06:25:00Z",
  done: 2,
  by_person: false,
  after_reading: false,
  standing: false,
  ...{ rule: null, can_switch: false },
  with_sound: false,
  runs_on: null,
  ...more,
});

/** hz as it keeps the entries: each press answers with all of them. */
function hz(...entries: OwnTime[]) {
  let now = entries;
  const answer = () => ({ session_id: pip, entries: now, today: 2, a_day: 48, last_run: "", works: false });
  const press = (make: (entry: OwnTime) => OwnTime[]) => async (request: Request) => {
    const { entry_id } = (await request.clone().json()) as { entry_id: string };
    now = now.flatMap((entry) => (entry.entry_id === entry_id ? make(entry) : [entry]));
    return answer();
  };
  return {
    "/api/heinzel/jobs": heinzelJobs({ jobs: [view()] }),
    "/api/heinzel/own-schedule": answer,
    "/api/heinzel/pause-own-entry": press((entry) => [
      { ...entry, state: "paused", by_person: true, next_at: null, line: PAUSED },
    ]),
    "/api/heinzel/resume-own-entry": press((entry) => [{ ...entry, state: "on", by_person: false, line: LINE }]),
    "/api/heinzel/drop-own-entry": press(() => []),
  };
}
const show = (answers: Record<string, unknown>, jobs: JobView[] = []) => ({
  ...mockApi(answers),
  ...renderPage(<Timetable sessionId={pip} name="Helga" jobs={heinzelJobs({ jobs })} />),
});

beforeEach(() => {
  localStorage.clear();
  sessionStorage.setItem("hz.token", "test-token");
});

it("says each entry in a line with its next time, and opens to the words it wakes with", async () => {
  const { container } = show(hz(washing()));
  expect(await screen.findByText(LINE)).toBeVisible();
  const row = screen.getByRole("listitem");
  expect(row).toHaveTextContent("Next on 4 March at 07:25");
  await userEvent.click(screen.getByText(LINE));
  expect(screen.getByText("Look whether the washing machine is done. It began at ten.")).toBeVisible();
  await expectAccessible(container);
});

it("says that nothing comes by itself only once both were read and hold nothing", async () => {
  show(hz());
  expect(
    await screen.findByText("Nothing yet. Helga only answers when you write. Try one, or tell Helga in the chat:"),
  ).toBeVisible();
});

it("still offers something to begin with beside what every Heinzel does at night, and not beside a reminder", async () => {
  const night = washing({ entry_id: "own-hz-dream", line: "Dreams, every day at 03:10", standing: true });
  const jobs = heinzelJobs({ jobs: [] });
  const begin = <Timetable sessionId={pip} name="Helga" jobs={jobs} onExample={vi.fn()} />;
  mockApi(hz(night));
  const { unmount } = renderPage(begin);
  expect(await screen.findByText(night.line)).toBeVisible();
  const examples = screen.getByRole("list", { name: /^You have not given Helga anything to do by itself yet\./ });
  expect(within(examples).getAllByRole("button")).toHaveLength(3);
  expect(screen.queryByText(/only answers when you write/)).toBeNull();
  unmount();
  mockApi(hz(night, washing()));
  renderPage(begin);
  expect(await screen.findByText(LINE)).toBeVisible();
  expect(screen.queryByText(/^You have not given/)).toBeNull();
});

it("puts jobs and reminders in one list, the soonest first and what every Heinzel does at night last", async () => {
  const job = view({ next_run: "2026-03-04T08:00:00Z" });
  const night = washing({ entry_id: "own-hz-dream", line: "Dreams, every day at 03:10", standing: true });
  show(hz(night, washing()), [job]);
  await screen.findByText(LINE);
  const rows = screen.getAllByRole("listitem").map((row) => row.textContent ?? "");
  expect(rows).toHaveLength(3);
  expect(rows[0]).toContain(LINE);
  expect(rows[1]).toContain(job.job.title);
  expect(rows[2]).toContain("Dreams");
  expect(screen.queryByText(/^Nothing yet/)).toBeNull();
});

it("says so when a part of it could not be read, and never that there is nothing", async () => {
  show({ ...hz(), "/api/heinzel/own-schedule": { status: 503, body: { error: "away" } } });
  expect(await screen.findByText("Not all of it could be read.")).toBeVisible();
  expect(screen.queryByText(/^Nothing yet/)).toBeNull();
});

it("pauses an entry and lets it go on, and says who alone can do that", async () => {
  const { calls } = show(hz(washing()));
  await userEvent.click(await screen.findByText(LINE));
  await userEvent.click(screen.getByRole("button", { name: `Pause: ${LINE}` }));
  expect(await screen.findByText(PAUSED)).toBeVisible();
  expect(screen.getByRole("listitem")).toHaveTextContent("You paused it, so it rests until you start it again.");
  await userEvent.click(screen.getByRole("button", { name: `Resume: ${PAUSED}` }));
  expect(await screen.findByText(LINE)).toBeVisible();
  expect(await posted(calls, "/pause-own-entry")[0]?.json()).toMatchObject({
    session_id: pip,
    entry_id: "own-washing",
  });
});

it("lets a reminder come with a sound, and takes that back; without a notification there is nothing to choose", async () => {
  const night = washing({
    entry_id: "own-hz-dream",
    line: "Dreams, every day at 03:10",
    standing: true,
    with_sound: null,
  });
  let now = [washing({ with_sound: true }), night];
  const answer = () => ({ session_id: pip, entries: now, today: 2, a_day: 48, last_run: "", works: false });
  const { calls } = show({
    ...hz(),
    "/api/heinzel/own-schedule": answer,
    "/api/heinzel/sound-own-entry": async (request: Request) => {
      const { on } = (await request.clone().json()) as { on: boolean };
      now = [washing({ with_sound: on }), night];
      return answer();
    },
  });
  await userEvent.click(await screen.findByText(LINE));
  const loud = screen.getByRole("switch", { name: "Tell me with a sound" }); // one, so none at the night's work
  expect(loud).toBeChecked();
  await userEvent.click(loud);
  await waitFor(() => expect(loud).not.toBeChecked());
  await userEvent.click(loud);
  await waitFor(() => expect(loud).toBeChecked());
  expect(calls.filter(({ url }) => url.includes("sound-own-entry"))).toHaveLength(2);
});

it("removes an entry after one question, and the keyboard goes on at the heading", async () => {
  show(hz(washing()));
  await userEvent.click(await screen.findByText(LINE));
  await userEvent.click(screen.getByRole("button", { name: `Remove: ${LINE}` }));
  const asked = await screen.findByRole("alertdialog", { name: "Remove this from its schedule?" });
  await userEvent.click(within(asked).getByRole("button", { name: "Remove" }));
  expect(
    await screen.findByText("Nothing yet. Helga only answers when you write. Try one, or tell Helga in the chat:"),
  ).toBeVisible();
  expect(screen.queryByText(LINE)).toBeNull();
  await waitFor(() => expect(screen.getByRole("heading", { name: "What Helga does by itself" })).toHaveFocus());
});

it("lets what hz set for every Heinzel be paused, and not removed", async () => {
  show(hz(washing({ entry_id: "own-hz-dream", line: "Dreams, every day at 03:10", prompt: "", standing: true })));
  await userEvent.click(await screen.findByText("Dreams, every day at 03:10"));
  expect(screen.getByText("Every Heinzel does this by itself. You can pause it.")).toBeVisible();
  expect(screen.getByRole("button", { name: /^Pause/ })).toBeEnabled();
  expect(screen.queryByRole("button", { name: /^Remove/ })).toBeNull();
});

it("says what keeps an entry: the day is used up, a last time that never came, a stranger's words", async () => {
  show(
    hz(
      washing({ entry_id: "own-1", line: "One", state: "waits" }),
      washing({ entry_id: "own-2", line: "Two: did not come", state: "missed", next_at: null, after_reading: true }),
    ),
  );
  await screen.findByText("One");
  const [waits, missed] = screen.getAllByRole("listitem") as [HTMLElement, HTMLElement];
  expect(waits).toHaveTextContent("It woke as often today as it may. This waits until tomorrow.");
  await userEvent.click(within(missed).getByText("Two: did not come"));
  expect(missed).toHaveTextContent("Is this what you want?");
  expect(within(missed).queryByRole("button", { name: /^Pause/ })).toBeNull();
});

it("says that it can't be read, and hz's reason when a press does not count", async () => {
  const refused = { status: 400, body: { error: "It is over already" } };
  show({ ...hz(washing()), "/api/heinzel/pause-own-entry": refused });
  await userEvent.click(await screen.findByText(LINE));
  await userEvent.click(screen.getByRole("button", { name: /^Pause/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("It is over already");
});

it("asks more often in the minute around a time, so that the open chat shows a waking at once", () => {
  const now = Date.parse("2026-03-04T06:25:00Z");
  expect(comesSoon("2026-03-04T06:25:50Z", now)).toBe(true);
  expect(comesSoon("2026-03-04T06:24:30Z", now)).toBe(true);
  expect(comesSoon("2026-03-04T06:27:00Z", now)).toBe(false);
  expect(comesSoon(null, now)).toBe(false);
});

const Chat = () => {
  useChatFollowsRuns(pip);
  return null;
};

it("tells the open chat of a waking, though no job ran", async () => {
  let last_run = "run-1 running";
  mockApi({
    "/api/heinzel/jobs": heinzelJobs(),
    "/api/heinzel/own-schedule": () => ({ session_id: pip, entries: [], today: 1, a_day: 48, last_run, works: true }),
  });
  const { client } = renderPage(<Chat />);
  const again = vi.spyOn(client, "invalidateQueries");
  await waitFor(() => expect(client.getQueryData(keys.heinzel.ownSchedule(pip))).toMatchObject({ last_run }));
  await waitFor(() => expect(client.getQueryData(keys.heinzel.jobs(pip))).toBeDefined());
  again.mockClear();
  last_run = "run-1 done";
  await client.refetchQueries({ queryKey: keys.heinzel.ownSchedule(pip) });
  await waitFor(() => expect(again).toHaveBeenCalledWith({ queryKey: keys.heinzel.session(pip) }));
});
