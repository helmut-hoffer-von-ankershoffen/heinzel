// Who gets the suggestions: asked once, at the first press, wherever it starts; nothing is chosen beforehand.

import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it } from "vitest";
import { base } from "@/test/chat";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { changeDraft, point, resetPoint, setPoint } from "./store";

const WORK = "Office (your work is in it)";
const open = {
  ready: false,
  reason: "No tracker is chosen for your suggestions. Choose one in Settings.",
  settings: "suggest",
  choices: [
    { name: "office", label: WORK },
    { name: "acme-tracker", label: "ACME Tracker" },
  ],
  unusable: null,
};
const ready = { ready: true, reason: null, tracker: "ACME Tracker", adapter: "acme-tracker", project: "heinzel" };

/** hz with `before` as its answer, and `after` once a tracker was saved. */
function hz(before: object, after: object = ready, set: () => unknown = () => "config.toml") {
  let saved = false;
  return mockApi({
    ...base,
    "/api/suggest/ready": () => (saved ? after : before),
    "/api/suggest/list": { suggestions: [], problem: null },
    "/api/system/config/set": () => {
      saved = true;
      return set();
    },
  });
}
const press = async () => userEvent.click(await screen.findByRole("button", { name: "Suggest a change" }));
const question = () => screen.findByRole("dialog", { name: "Who gets your suggestions?" });
const picker = () => screen.findByRole("dialog", { name: "Pick what should be different" });
const sets = (calls: Request[]) => calls.filter((call) => call.url.includes("/config/set"));

beforeEach(() => {
  resetPoint();
  document.elementsFromPoint = () => [];
});
afterEach(() => {
  act(resetPoint);
  Reflect.deleteProperty(document, "elementsFromPoint");
});

it("asks at the first press, saves the pressed one, goes on to pointing, and never asks again", async () => {
  const { calls } = hz(open);
  renderAt("/");
  await press();
  const asked = await question();
  await expectAccessible(asked);
  expect(asked).toHaveTextContent("Nothing is sent before you press Send.");
  const choices = within(asked).getAllByRole("listitem");
  expect(choices.map((each) => each.textContent)).toEqual([WORK, "ACME Tracker"]);
  // None stands chosen, and Enter right away takes none: the tracker of the person's work least of all.
  expect(asked.querySelector("[aria-checked], [aria-pressed], [aria-selected], :checked")).toBeNull();
  expect(asked).toHaveFocus();
  await userEvent.keyboard("{Enter}");
  expect(sets(calls)).toEqual([]);

  await userEvent.click(within(asked).getByRole("button", { name: "ACME Tracker" }));
  await picker();
  expect(screen.queryByRole("dialog", { name: "Who gets your suggestions?" })).toBeNull();
  expect(sets(calls).map((call) => new URL(call.url).search)).toEqual([
    "?key=suggest.tracker&value=acme-tracker&scope=user",
  ]);
  await userEvent.keyboard("{Escape}");
  await press();
  await picker();
  expect(calls.some((call) => call.url.includes("/suggest/send"))).toBe(false);
});

it("asks from the key and the menu too, and closing it chooses nothing", async () => {
  const { calls } = hz(open);
  renderAt("/");
  await screen.findByRole("button", { name: "Suggest a change" });
  await userEvent.keyboard("{Control>}{Shift>}U{/Shift}{/Control}");
  await question();
  await userEvent.keyboard("{Escape}");
  expect(point().stage).toBe("off");
  await userEvent.click(screen.getByRole("button", { name: /Mira/ }));
  // The list is there before anything was sent.
  expect(screen.getByRole("menuitem", { name: "Your suggestions" })).toHaveAttribute("href", "/?panel=suggestions");
  await userEvent.click(screen.getByRole("menuitem", { name: /^Suggest a change/ }));
  await userEvent.click(within(await question()).getByRole("button", { name: "Close" }));
  expect(point().stage).toBe("off");
  expect(sets(calls)).toEqual([]);
});

it("says beside Send where it goes, and nothing of the makers when that is the tracker of the person's work", async () => {
  hz(open, { ...ready, tracker: "Office", adapter: "office", project: "work" });
  setPoint({
    draft: {
      ...{ text: "Larger letters", kind: "wish", picture: "failed", bare: false, marks: [], unanswered: false },
      place: { page: "Today", element: "Today", sort: "part", window: "", theme: "dark" },
    },
  });
  renderAt("/");
  await press();
  await userEvent.click(within(await question()).getByRole("button", { name: WORK }));
  const sheet = await screen.findByRole("dialog", { name: "Suggest a change" });
  expect(within(sheet).getByText(/^It goes to Office and nowhere else\./)).toBeVisible();
  expect(sheet).not.toHaveTextContent(/makers/);
});

it("goes back to words that were written before", async () => {
  hz(open);
  setPoint({
    draft: {
      ...{ text: "", kind: "wish", picture: "failed", bare: false, marks: [], unanswered: false },
      place: { page: "Today", element: "Today", sort: "part", window: "", theme: "dark" },
    },
  });
  changeDraft({ text: "Larger letters" });
  renderAt("/");
  await press();
  await userEvent.click(within(await question()).getByRole("button", { name: "ACME Tracker" }));
  await waitFor(() => expect(point().stage).toBe("write"));
  expect(point().draft?.text).toBe("Larger letters");
});

it("leads to the chosen connector's setup before pointing or sending", async () => {
  const reason = "Set up ACME Tracker in Settings before sending suggestions.";
  const { calls } = hz(open, { ready: false, choices: [], reason, settings: "acme", tracker: "ACME Tracker" });
  const { router } = renderAt("/");
  await press();
  const asked = await question();
  await userEvent.click(within(asked).getByRole("button", { name: "ACME Tracker" }));
  const link = await within(asked).findByRole("link", { name: "Set up ACME Tracker" });
  expect(within(asked).getByText(reason)).toBeVisible();
  await userEvent.click(link);
  expect(router.state.location.search).toBe("?settings=acme");
  expect(point().stage).toBe("off");
  expect(calls.some((call) => call.url.includes("/suggest/send"))).toBe(false);
});

it("says where to add one when none is installed", async () => {
  hz({ ...open, choices: [], settings: "plugins" });
  const { router } = renderAt("/");
  await press();
  const asked = await question();
  expect(asked).toHaveTextContent("Nothing installed here takes suggestions yet");
  await expectAccessible(asked);
  await userEvent.click(within(asked).getByRole("link", { name: "Open Plugins" }));
  expect(router.state.location.search).toBe("?settings=plugins&plugins=discover");
  expect(point().stage).toBe("off");
});

it("says what is wrong with the one chosen before, and why a choice was not kept", async () => {
  const unusable = "The tracker chosen for your suggestions, gone, is not installed.";
  hz({ ...open, unusable }, { ...open, unusable }, () => ({ status: 400, body: { error: "The file is locked." } }));
  renderAt("/");
  await press();
  const asked = await question();
  expect(within(asked).getByRole("alert")).toHaveTextContent(unusable);
  await userEvent.click(within(asked).getByRole("button", { name: "ACME Tracker" }));
  await waitFor(() => expect(within(asked).getByRole("alert")).toHaveTextContent("The file is locked."));
  expect(point().stage).toBe("ask");
});

it("leads to Settings with an hz from before the question, which names no choices", async () => {
  const { reason, settings } = open;
  hz({ ready: false, reason, settings });
  renderAt("/");
  await press();
  const asked = await question();
  expect(asked).toHaveTextContent(reason);
  expect(within(asked).getByRole("link", { name: "Open Settings" })).toHaveAttribute("href", "/?settings=suggest");
});
