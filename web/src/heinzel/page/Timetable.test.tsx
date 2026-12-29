// What it does by itself: the time is pressed to pick another, the switch says what off means, and one can be written by hand.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import type { HeinzelJobs } from "@/heinzel/jobs/types";
import { renderPage, sessionId } from "@/test/heinzelPage";
import { heinzelJobs, morning, run, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { Timetable } from "./Timetable";

const NOW = new Date("2026-12-26T12:00:00+01:00");
const DAILY = morning({
  when: {
    times: ["09:00"],
    days: [],
    every_minutes: null,
    first: null,
    last: null,
    but: null,
    of_month: null,
    not_after: null,
  },
});
const on = (more: object = {}) => view({ job: DAILY, next_run: "2026-12-27T09:00:00+01:00", last_run: null, ...more });

beforeEach(() => void vi.useFakeTimers({ now: NOW, toFake: ["Date"] }));
afterEach(() => void vi.useRealTimers());

function Page({ first, retired }: { first: HeinzelJobs; retired: boolean }) {
  const jobs = useHeinzelJobs(sessionId).data ?? first;
  return <Timetable sessionId={sessionId} name="Helmi" jobs={jobs} retired={retired} />;
}

/** The table over an hz that keeps what is posted; `sent` is every change it was asked for. */
function shown(jobs: HeinzelJobs["jobs"], more: Partial<HeinzelJobs> = {}, retired = false) {
  let now = heinzelJobs({ session_id: sessionId, jobs, zone: "Europe/Berlin", ...more });
  const sent: Record<string, unknown>[] = [];
  const keep = async (request: Request) => {
    const body = await request.clone().json();
    sent.push(body);
    const its = (one: HeinzelJobs["jobs"][number]) =>
      body.at && one.job.job_id === body.job_id
        ? { ...one, job: { ...one.job, when: { ...one.job.when, times: body.at } } }
        : one;
    now = { ...now, jobs: now.jobs.map(its) };
    return now;
  };
  mockApi({
    "/api/heinzel/own-schedule": {
      session_id: sessionId,
      entries: [],
      today: 0,
      a_day: 48,
      last_run: "",
      works: false,
    },
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/job-runs": [],
    "/api/heinzel/save-job": keep,
    "/api/heinzel/pause-job": keep,
    "/api/heinzel/resume-job": keep,
  });
  const page = renderPage(<Page first={now} retired={retired} />);
  return { sent, ...page };
}

describe("what comes when", () => {
  it("opens the job a link leads to, and only that one", async () => {
    const other = view({ job: { ...DAILY, job_id: "job-2", title: "Dinners" }, last_run: null });
    const now = heinzelJobs({ session_id: sessionId, jobs: [on(), other], zone: "Europe/Berlin" });
    mockApi({ "/api/heinzel/jobs": now, "/api/heinzel/job-runs": [] });
    renderPage(<Timetable sessionId={sessionId} name="Helmi" jobs={now} wanted="job-2" />);
    expect(screen.getByRole("button", { name: /^Dinners/ })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: new RegExp(`^${DAILY.title}`) })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("says when a pause ends by itself", () => {
    shown([on({ state: "paused", next_run: null, paused_until: "2026-12-28T08:00:00+01:00" })]);
    expect(screen.getByRole("listitem")).toHaveTextContent("Off, starts again on Monday at 08:00");
  });

  it("says the days, the next time and what it wrote last", async () => {
    const said = run({
      meant_for: "2026-12-25T09:00:00+01:00",
      started_at: "2026-12-25T09:00:00+01:00",
      report: "Two things today: the dentist, and dinner.",
    });
    const { container } = shown([on({ last_run: said })]);
    const row = screen.getByRole("listitem");
    expect(row).toHaveTextContent("Every day · next: tomorrow at 09:00");
    expect(row).toHaveTextContent("Yesterday at 09:00 Helmi wrote: “Two things today: the dentist, and dinner.”");
    await expectAccessible(container);
  });

  it("says that it tells with a sound, and takes that back with its switch", async () => {
    const { sent } = shown([on({ job: { ...DAILY, tell: "every-time", with_sound: true } })]);
    const row = screen.getByRole("listitem");
    expect(row).toHaveTextContent("Every day · next: tomorrow at 09:00 · with a sound");
    await userEvent.click(screen.getByRole("button", { name: new RegExp(`^${DAILY.title}`) }));
    const loud = screen.getByRole("switch", { name: "Tell me with a sound" });
    expect(loud).toBeChecked();
    await userEvent.click(loud);
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ job_id: DAILY.job_id, with_sound: false });
  });

  it("says nothing of a sound for a job that sends no notifications", async () => {
    shown([on({ job: { ...DAILY, tell: "never", with_sound: true } })]);
    expect(screen.getByRole("listitem")).not.toHaveTextContent("with a sound");
    await userEvent.click(screen.getByRole("button", { name: new RegExp(`^${DAILY.title}`) }));
    expect(screen.queryByRole("switch", { name: "Tell me with a sound" })).toBeNull();
  });

  it("says the one day that is different", () => {
    const but = [{ day: "2026-12-27", at: ["20:00"] }];
    shown([on({ job: { ...DAILY, when: { ...DAILY.when, but } } })]);
    expect(screen.getByText(/^Every day, but tomorrow at 20:00/)).toBeInTheDocument();
  });

  it("changes the time with a press, a pick and Done", async () => {
    const user = userEvent.setup();
    const { sent } = shown([on()]);
    await user.click(screen.getByRole("button", { name: "09:00, change the time of Prepare my day" }));
    const time = screen.getByLabelText("At what time?");
    expect(time).toHaveFocus();
    await user.clear(time);
    await user.type(time, "07:00");
    await user.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ job_id: DAILY.job_id, at: ["07:00"], days: [], task: DAILY.task });
    expect(await screen.findByRole("status")).toHaveTextContent("Saved");
    expect(screen.queryByLabelText("At what time?")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /change the time/ })).toHaveFocus();
  });

  it("leaves the time as it was with Escape", async () => {
    const user = userEvent.setup();
    const { sent } = shown([on()]);
    await user.click(screen.getByRole("button", { name: /change the time/ }));
    await user.keyboard("{Escape}");
    expect(screen.queryByLabelText("At what time?")).not.toBeInTheDocument();
    expect(sent).toHaveLength(0);
  });

  it("says how long off is, and switches on again", async () => {
    const { sent } = shown([on({ state: "paused", next_run: null })]);
    expect(screen.getByRole("listitem")).toHaveTextContent("Off until you switch it on · Every day");
    const toggle = screen.getByRole("switch", { name: "Prepare my day" });
    expect(toggle).not.toBeChecked();
    await userEvent.click(toggle);
    await waitFor(() => expect(sent).toEqual([{ session_id: sessionId, job_id: DAILY.job_id }]));
  });

  it("opens all of it where one time cannot say it", async () => {
    shown([view({ next_run: null })]);
    await userEvent.click(screen.getByRole("button", { name: "Change the times of Look after the blog" }));
    expect(await screen.findByRole("textbox", { name: "What should Helmi do?" })).toBeVisible();
  });

  it("takes one written by hand, and nothing without words", async () => {
    const user = userEvent.setup();
    const { sent } = shown([]);
    expect(
      await screen.findByText("Nothing yet. Helmi only answers when you write. Try one, or tell Helmi in the chat:"),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add one" }));
    await user.click(screen.getByRole("button", { name: "Switch it on" }));
    expect(sent).toHaveLength(0);
    await user.type(screen.getByRole("textbox", { name: "What should Helmi do?" }), "Water the plants");
    await user.click(screen.getByRole("button", { name: "Switch it on" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ job_id: "", task: "Water the plants", at: ["07:00"] });
  });

  it("says what was just set up without a promise that nobody keeps now", async () => {
    const jobs = heinzelJobs({ session_id: sessionId, jobs: [on()] });
    mockApi({ "/api/heinzel/jobs": jobs, "/api/heinzel/changes": { session_id: sessionId, changes: [], more: false } });
    const begun = jobs.jobs[0]?.job.job_id;
    renderPage(<Timetable sessionId={sessionId} name="Helmi" jobs={jobs} waits="Waits until tomorrow" begun={begun} />);
    expect(screen.getByRole("status")).toHaveTextContent("Set up a moment ago.");
    expect(screen.getByText("Waits until tomorrow · Every day")).toBeVisible();
    expect(screen.queryByText("On", { exact: true })).not.toBeInTheDocument();
  });

  it("only shows what a retired one did", async () => {
    shown([on()], {}, true);
    expect(screen.getByRole("heading", { name: "What Helmi did by itself" })).toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(within(screen.getByRole("listitem")).getAllByRole("button")).toHaveLength(1);
    await userEvent.setup().click(screen.getByRole("button", { name: "Prepare my day" }));
    expect(await screen.findByRole("region", { name: "What Helmi said" })).toBeInTheDocument();
    for (const role of ["textbox", "combobox", "switch"]) expect(screen.queryByRole(role)).not.toBeInTheDocument();
    expect(within(screen.getByRole("listitem")).getAllByRole("button")).toHaveLength(1);
  });
});
