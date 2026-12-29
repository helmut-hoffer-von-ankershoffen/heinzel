import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { renderPage } from "@/test/heinzelPage";
import { ask, cardDone, inFolder as folder, heinzelJobs, job, kuno, pip, reads, suggest, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { AccessSection } from "./AccessSection";
import { JobAsks } from "./JobAsks";
import type { HeinzelAsk, HeinzelJobs } from "./types";

const facts = (within_: HTMLElement) =>
  within(within_)
    .getAllByRole("listitem")
    .map((item) => item.textContent);

/** hz with one question; the press is answered when the person at their Mac has done something. */
function hz(question: HeinzelAsk, more: Partial<HeinzelJobs> = {}) {
  let decide: (answer: unknown) => void = () => {};
  const answer = new Promise((resolve) => {
    decide = resolve;
  });
  let now = heinzelJobs({ jobs: [], ...more, asks: [question] });
  mockApi({ "/api/heinzel/jobs": () => now, "/api/heinzel/answer-ask": () => answer });
  renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} />);
  return {
    confirmed: () => {
      const says = "Works in ~/blog by itself, with your rights and internet";
      now = heinzelJobs({ access: folder(), done: [cardDone({ about: "heinzel", says })] });
      decide({ ...now, created: null });
    },
    refused: (error: string) => decide({ status: 400, body: { error } }),
  };
}

const ALL = "Each time Pip works for you, until you take it back: inside Pip, under Customize";
const NOW = "Your Mac asks you now. Confirm there with your finger or password.";

it("says what a folder means, what waits for the person, and that their Mac asks them", async () => {
  hz(ask({ access: folder(), why: "" }));
  const card = await screen.findByRole("region", { name: "Pip asks for more access" });
  expect(facts(card)).toEqual([
    "Works in ~/blog by itself, with your rights and internet",
    "What it opens goes to the AI it uses",
    "Runs any command there, and reads and changes every file, hidden ones too",
    "Reaches the internet, and git with your sign-in at the servers its repository names when you say yes",
    "Where git signs in with https, a command can read the password or token git uses there. hz does not check where it goes",
    "Closed to it: your other folders, your apps, your other passwords and keys, and background services",
    "Told to leave to you: any spending, every message, deleting for good outside the folder. hz does not check what a program does in the folder or what goes from it to a web server",
    "What it leaves there, such as a script or a git hook, runs with all your rights when you or a program start it later",
    "Asks nobody while it runs, up to an hour. You can stop it at any time",
    "After your press your Mac asks for your finger or password",
    ALL,
  ]);
  expect(screen.queryByText(NOW)).toBeNull();
  await expectAccessible(card);
});

it("names the servers git may sign in at, each once, and the jobs that work there", async () => {
  const servers = { https: ["example.org"], ssh: ["git@example.org", "git@example.com:2222"] };
  hz(ask({ access: folder(), why: "", servers }), { jobs: [view({ job: job({ title: "Tend the blog" }) })] });
  const card = await screen.findByRole("region", { name: "Pip asks for more access" });
  expect(facts(card)).toContain("Reaches the internet, and git with your sign-in at example.org, example.com:2222");
  expect(facts(card)).toContain("What it works on there now: “Tend the blog”");
  await expectAccessible(card);
});

it("says that git signs in nowhere where the folder names no server", async () => {
  hz(suggest({ ...kuno, access: folder() }, { servers: {} }));
  const says = "Reaches the internet. The folder names no server of git, so git signs in nowhere";
  expect(await screen.findByText(says)).toBeVisible();
});

it("says of a rehearsal that the folder stays as it is", async () => {
  hz(ask({ access: folder(true), why: "" }));
  const card = await screen.findByRole("region", { name: "Pip asks for more access" });
  expect(facts(card)).toEqual([
    "Rehearses in a copy of ~/blog",
    "What it opens goes to the AI it uses",
    "Each run works in a fresh copy of the folder, without internet or your sign-ins",
    "The folder stays as it is, and no command can send anything from this Mac",
    "Asks nobody while it runs, up to an hour. You can stop it at any time",
    "After your press your Mac asks for your finger or password",
    ALL,
  ]);
});

it("waits for the person at their Mac, and counts only then", async () => {
  const mac = hz(ask({ access: folder(), why: "" }));
  await userEvent.click(await screen.findByRole("button", { name: "Allow" }));
  expect(await screen.findByText(NOW)).toBeVisible();
  expect(screen.getByRole("button", { name: "Allow" })).toBeDisabled();
  mac.confirmed();
  expect(await screen.findByText(/^Saved: Works in ~\/blog by itself/)).toBeVisible();
  expect(screen.queryByText(NOW)).toBeNull();
});

it("says why nothing was allowed, and the question stays", async () => {
  const mac = hz(suggest({ ...kuno, access: folder(true) }));
  const create = await screen.findByRole("button", { name: "Create Kuno" });
  const look = "Rehearses in a copy of ~/blog";
  expect(screen.getByText(look)).toBeVisible();
  await userEvent.click(create);
  expect(await screen.findByText(NOW)).toBeVisible();
  mac.refused("You did not confirm it, so nothing is allowed");
  expect(await screen.findByRole("alert")).toHaveTextContent("You did not confirm it, so nothing is allowed.");
  expect(screen.queryByText(NOW)).toBeNull();
  expect(screen.getByRole("button", { name: "Create Kuno" })).toBeVisible();
});

it("asks nobody's Mac for data or for a no", async () => {
  hz(ask({ access: reads("calendar") }));
  await userEvent.click(await screen.findByRole("button", { name: "Allow" }));
  expect(screen.queryByText(NOW)).toBeNull();
});

it("shows the real work as new beside the rehearsal before it", async () => {
  hz(ask({ access: folder(), has: folder(true), why: "" }));
  const list = async (name: string) => facts(await screen.findByRole("list", { name }));
  expect(await list("New")).toEqual(["Works in ~/blog by itself, with your rights and internet"]);
  expect(await list("No longer after your yes")).toEqual(["Rehearses in a copy of ~/blog"]);
});

it("says before the press why nobody could confirm it here, and leaves only the no", async () => {
  hz(ask({ access: folder(), problem: "hz can only ask you yourself on a Mac, and a folder needs that" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("hz can only ask you yourself on a Mac");
  expect(screen.queryByRole("button", { name: "Allow" })).toBeNull();
  expect(screen.getByRole("button", { name: "Not now" })).toBeEnabled();
});

it.each([
  [true, 1],
  [false, 0],
])("says how a folder is given only where one can be: %s", async (folders, lines) => {
  mockApi({ "/api/heinzel/jobs": () => heinzelJobs({ access: reads("calendar"), folders }) });
  renderPage(<AccessSection sessionId={pip} name="Pip" retired={false} />);
  await screen.findByText("When Pip works by itself");
  expect(screen.queryAllByText(/tell Pip in its chat which one/)).toHaveLength(lines);
});
