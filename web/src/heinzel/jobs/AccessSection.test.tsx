// What a Heinzel may use, on its page: a plain list, a card before anything new counts, one press to take it back.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { dataRights } from "@/test/dataRights";
import { posted, renderPage } from "@/test/heinzelPage";
import { ask, heinzelJobs, pip, reads } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { AccessSection } from "./AccessSection";
import type { Access, HeinzelJobs } from "./types";

/** hz as it keeps what a Heinzel may use: a question replaces the one before, and only a yes changes it. */
function show(more: Partial<HeinzelJobs> = {}, retired = false, asked: (wanted: Access) => Access = (one) => one) {
  let now = heinzelJobs(more);
  const api = mockApi({
    ...dataRights(pip, {}),
    "/api/org/calendars": { provider: "larch-days", read: ["Ada", "Family"], switched_off: ["Club"], problem: "" },
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/ask-access": async (request: Request) => {
      const { access } = (await request.clone().json()) as { access: Access };
      const question = ask({ by: "person", why: "", access: asked(access), has: now.access });
      now = { ...now, asks: [question] };
      return question;
    },
    "/api/heinzel/answer-ask": async (request: Request) => {
      const { yes } = await request.clone().json();
      now = { ...now, asks: [], access: yes ? (now.asks[0]?.access ?? now.access) : now.access };
      return { ...now, created: null };
    },
    "/api/heinzel/take-access": () => {
      now = { ...now, access: reads() };
      return now;
    },
  });
  const page = renderPage(<AccessSection sessionId={pip} name="Pip" look={{}} retired={retired} />);
  return { ...api, ...page, access: () => now.access };
}
const CALENDARS = "Ada and Family. Switched off, so not read: Club";
const rows = async () =>
  within(await screen.findByRole("list", { name: /^In its jobs/ }))
    .getAllByRole("listitem")
    .map((row) => row.textContent);

it("lists what it reads and what it could read here, each with one press", async () => {
  const { container } = show({ access: reads("calendar"), readable: ["work-items", "calendar", "mail"] });
  await screen.findByText(CALENDARS);
  expect(await rows()).toEqual([
    `Reads your calendars${CALENDARS}Take back`,
    "Your mailLet it read",
    "Your issuesLet it read",
  ]);
  expect(screen.getByText("Not possible here yet: your documents.")).toBeVisible();
  expect(await screen.findByText("It asks you when it needs something of yours.")).toBeVisible();
  await expectAccessible(container);
});

it("says under each what it reads from, and what keeps it from being read", async () => {
  const problem = "The sign-in to your mailbox has ended. Sign in again in Settings.";
  const sources = [
    { data: "mail", provider: "larch-mail", others: [], problem },
    { data: "calendar", provider: "larch-days", others: [], problem: "" },
    { data: "work-items", provider: null, others: [], problem: "Nothing is connected yet for your issues." },
  ] satisfies HeinzelJobs["sources"];
  show({ access: reads("mail", "calendar"), readable: ["mail", "calendar", "work-items"], sources });
  await screen.findByText(CALENDARS);
  expect(await rows()).toEqual([`Reads your mail${problem}Take back`, `Reads your calendars${CALENDARS}Take back`]);
  // What it has not and could not have is no row with a reason of its own.
  expect(screen.getByText("Not possible here yet: your issues and your documents.")).toBeVisible();
  expect(screen.getByRole("button", { name: "Open Settings" })).toBeVisible();
});

it("shows the card before anything new counts, for all it may use then", async () => {
  const { calls, access } = show({ access: reads("calendar") });
  await userEvent.click(await screen.findByRole("button", { name: "Let it read: your issues" }));
  const card = await screen.findByRole("region", { name: "Let Pip use this in its jobs?" });
  expect(within(card).getByRole("list", { name: "New" })).toHaveTextContent("Reads your issues");
  expect(within(card).getByRole("list", { name: "It may use already" })).toHaveTextContent("Reads your calendars");
  expect(access()).toEqual(reads("calendar"));
  expect(await posted(calls, "/heinzel/ask-access")[0]?.json()).toEqual({
    session_id: pip,
    access: reads("calendar", "work-items"),
  });
  await userEvent.click(within(card).getByRole("button", { name: "Allow" }));
  await waitFor(() => expect(access()).toEqual(reads("calendar", "work-items")));
  await waitFor(async () =>
    expect(await rows()).toEqual([`Reads your calendars${CALENDARS}Take back`, "Reads your issuesTake back"]),
  );
});

it("takes one thing back with one press and keeps the other", async () => {
  const { calls, access } = show({ access: reads("calendar", "work-items") });
  await userEvent.click(await screen.findByRole("button", { name: "Take back: Reads your issues" }));
  expect(await screen.findByText("Taken back. Pip works on without it.")).toBeVisible();
  expect(access()).toEqual(reads("calendar"));
  expect(posted(calls, "/heinzel/answer-ask")).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "Take back: Reads your calendars" }));
  await waitFor(() => expect(access()).toEqual(reads()));
  expect(posted(calls, "/heinzel/take-access")).toHaveLength(1);
});

it("answers nothing by itself that would give more than it takes back", async () => {
  const { calls, access } = show({ access: reads("calendar", "work-items") }, false, () => reads("calendar", "mail"));
  await userEvent.click(await screen.findByRole("button", { name: "Take back: Reads your issues" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("That did not go through. Try again.");
  expect(posted(calls, "/heinzel/answer-ask")).toHaveLength(0);
  expect(access()).toEqual(reads("calendar", "work-items"));
});

it("offers no data to a Heinzel that works in a folder, and changes nothing of a retired one", async () => {
  const access: Access = { may: [{ kind: "folder", folder: "/Users/ada/blog" }] };
  const first = show({ access });
  expect(await rows()).toEqual(["Works in ~/blog and may run any command there, with your rightsTake back"]);
  expect(screen.getByText("A Heinzel that works in a folder reads none of your data.")).toBeVisible();
  first.unmount();
  show({ access }, true);
  expect(await rows()).toEqual(["Works in ~/blog and may run any command there, with your rights"]);
  expect(screen.queryByRole("button")).toBeNull();
});
