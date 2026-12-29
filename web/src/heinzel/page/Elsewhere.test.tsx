// A field of a Heinzel's page is open while its chat or another window changes the same thing: until somebody types in
// it the field follows, so Done never brings back what stood there before, and "Saved" is said only of what hz has.
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef, useState } from "react";
import { expect, it } from "vitest";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import type { HeinzelJob, HeinzelJobs } from "@/heinzel/jobs/types";
import { renderPage, snapshot } from "@/test/heinzelPage";
import { heinzelJobs, job, morning, pip, view } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { Head } from "./Head";
import { HelpsWith } from "./HelpsWith";
import { Timetable } from "./Timetable";

const at = (time: string, saved: number) =>
  view({ job: morning({ when: { ...morning().when, times: [time], days: [] } }), saved, last_run: null });
const skill = (more: object) => ({
  name: "water-the-plants",
  title: "Water the plants",
  description: "Water them.",
  state: "on",
  comes_with: "",
  users: [],
  needs: [],
  ...more,
});

function Page() {
  const jobs = useHeinzelJobs(pip).data;
  return jobs ? (
    <>
      <HelpsWith sessionId={pip} name="Pip" role={jobs.role} fixed={false} />
      <Timetable sessionId={pip} name="Pip" jobs={jobs} />
    </>
  ) : null;
}

function show(start: HeinzelJobs, more: Record<string, unknown> = {}) {
  let now = start;
  const sent: Record<string, unknown>[] = [];
  mockApi({
    "/api/heinzel/own-schedule": { session_id: pip, entries: [], today: 0, a_day: 48, last_run: "", works: false },
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/job-runs": [],
    "/api/heinzel/save-job": async (request: Request) => {
      const body = await request.clone().json();
      sent.push(body);
      now = heinzelJobs({ jobs: [at(body.at[0], body.saw + 1)] });
      return now;
    },
    "/api/heinzel/set-role": async (request: Request) => {
      const body = await request.clone().json();
      sent.push(body);
      now = { ...now, role: body.role };
      return now;
    },
    ...more,
  });
  const page = renderPage(<Page />);
  const elsewhere = async (next: HeinzelJobs) => {
    now = next;
    await act(() => page.client.invalidateQueries());
  };
  return { sent, elsewhere };
}
const clock = (time: string) => screen.findByRole("button", { name: `${time}, change the time of Prepare my day` });

it("follows the time while nobody has picked one, and Done brings nothing back", async () => {
  const { sent, elsewhere } = show(heinzelJobs({ jobs: [at("07:00", 7)] }));
  await userEvent.click(await clock("07:00"));
  expect(screen.getByLabelText("At what time?")).toHaveValue("07:00");
  await elsewhere(heinzelJobs({ jobs: [at("21:30", 8)] }));
  await waitFor(() => expect(screen.getByLabelText("At what time?")).toHaveValue("21:30"));
  await userEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(sent).toEqual([]);
  expect(screen.queryByText("Saved")).toBeNull();
  expect(await clock("21:30")).toBeVisible();
});

it("sends the time that was picked over the one of now, and says Saved only while it stands", async () => {
  const { sent, elsewhere } = show(heinzelJobs({ jobs: [at("07:00", 7)] }));
  await userEvent.click(await clock("07:00"));
  fireEvent.change(screen.getByLabelText("At what time?"), { target: { value: "06:15" } });
  await elsewhere(heinzelJobs({ jobs: [at("21:30", 8)] }));
  await clock("21:30");
  expect(screen.getByLabelText("At what time?")).toHaveValue("06:15");
  await userEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(await clock("06:15")).toBeVisible();
  expect(sent).toMatchObject([{ at: ["06:15"], saw: 8 }]);
  expect(screen.getByText("Saved")).toBeVisible();
  await elsewhere(heinzelJobs({ jobs: [at("22:00", 11)] }));
  expect(await clock("22:00")).toBeVisible();
  expect(screen.queryByText("Saved")).toBeNull();
});

it("follows what it is there for, and writes over the words that stood there when somebody began", async () => {
  const { sent, elsewhere } = show(heinzelJobs({ role: "My day." }));
  await userEvent.click(await screen.findByRole("button", { name: "Change what Pip helps with" }));
  await elsewhere(heinzelJobs({ role: "The garden." }));
  await waitFor(() => expect(screen.getByRole("textbox")).toHaveValue("The garden."));
  await userEvent.type(screen.getByRole("textbox"), "{Enter}");
  expect(sent).toEqual([]);
  await userEvent.click(await screen.findByRole("button", { name: "Change what Pip helps with" }));
  await userEvent.type(screen.getByRole("textbox"), " And the roses.{Enter}");
  await waitFor(() => expect(sent).toMatchObject([{ role: "The garden. And the roses.", saw: "The garden." }]));
});

let rename = (_: string) => {};
function Its() {
  const [name, setName] = useState("Helmi");
  rename = setName;
  return (
    <Head snapshot={{ ...snapshot, name }} jobs={undefined} activity={undefined} mood={null} heading={createRef()} />
  );
}

it("keeps the name it got elsewhere while the field was open", async () => {
  const sent: unknown[] = [];
  mockApi({
    "/api/heinzel/note": { row: { mark: { strangers: false }, tags: [] }, sections: [], links_to: [] },
    "/api/heinzel/latest-profile-proposal": null,
    "/api/heinzel/profile": async (request: Request) => {
      sent.push(await request.clone().json());
      return snapshot;
    },
  });
  renderPage(<Its />);
  await userEvent.click(screen.getByRole("button", { name: "Change the name" }));
  act(() => rename("Nele"));
  expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Nele");
  await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "{Enter}");
  expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Nele");
  expect(sent).toEqual([]);
});

const goesBy = (more: Partial<HeinzelJob> = {}) =>
  heinzelJobs({ jobs: [view({ job: job({ skill: "water-the-plants", ...more }), last_run: null })] });

it("says that the skill of a job is in the trash, and one press brings it back", async () => {
  let there = false;
  show(goesBy(), {
    "/api/heinzel/skills": (request: Request) => ({
      skills:
        (new URL(request.url).searchParams.get("away") === "true") === there
          ? []
          : [skill({ state: there ? "on" : "retired" })],
      folder: "",
      problems: [],
    }),
    "/api/heinzel/skill-bring-back": () => {
      there = true;
      return skill({ state: "on" });
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Look after the blog", expanded: false }));
  expect(await screen.findByText(/^“Water the plants” is in the trash, so this job can't run\./)).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Bring it back" }));
  await waitFor(() => expect(screen.queryByText(/is in the trash/)).toBeNull());
  await waitFor(() =>
    expect(screen.getByRole("combobox", { name: "Skill it goes by" })).toHaveDisplayValue("Water the plants"),
  );
});

it("says that the skill of a job is switched off for this one, and switches it on", async () => {
  const pressed: unknown[] = [];
  const users = (off: boolean) => [{ heinzel: pip, name: "Pip", times: 0, last: null, jobs: [], off }];
  show(goesBy(), {
    "/api/heinzel/skills": () => ({
      skills: [skill({ users: users(pressed.length === 0) })],
      folder: "",
      problems: [],
    }),
    "/api/heinzel/skill-switch": async (request: Request) => {
      pressed.push(await request.clone().json());
      return skill({ users: users(false) });
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Look after the blog", expanded: false }));
  expect(await screen.findByText("“Water the plants” is switched off for Pip, so this job can't run.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Switch it on" }));
  await waitFor(() => expect(screen.queryByText(/is switched off/)).toBeNull());
  expect(pressed).toEqual([{ name: "water-the-plants", heinzel: pip, on: true }]);
});
