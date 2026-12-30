// "Suggest a change" in the whole app, without a real screen: what is offered when, what the picker lets through, and
// that nothing written is ever lost. The picture itself, touch and two engines: web/e2e/point.mjs.

import { QueryClient } from "@tanstack/react-query";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, onTestFinished, vi } from "vitest";
import { keys } from "@/api/keys";
import { forgetDrafts } from "@/lib/keptDrafts";
import { base } from "@/test/chat";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { point, reloadPoint, resetPoint, setPoint, startPointing } from "./store";
import { wayTo } from "./way";

const sent = {
  key: "ACME-1",
  title: "Larger letters",
  url: "https://acme.invalid/ACME-1",
  picture: "none",
  problem: null,
  followed: true,
};
const item = {
  key: "ACME-1",
  title: "Larger letters",
  url: "https://acme.invalid/ACME-1",
  kind: "wish",
  sent_at: "2026-12-24T09:00:00Z",
  state: "in_progress",
  closed_at: null,
  done: false,
  released_in: null,
  outcome: null,
};
const closed = { closed_at: "2026-12-24T10:00:00Z", state: "closed" };
const answers = (more: Record<string, unknown> = {}) => ({
  ...base,
  "/api/suggest/ready": {
    ready: true,
    reason: null,
    tracker: "ACME Tracker",
    adapter: "acme-tracker",
    project: "ACME",
  },
  "/api/system/info": { version: "0.9.99", modules: [] },
  "/api/suggest/list": { suggestions: [], problem: null },
  "/api/suggest/send": sent,
  ...more,
});
const bar = () => screen.findByRole("dialog", { name: "Pick what should be different" });
const sheet = () => screen.findByRole("dialog", { name: "Suggest a change" });

let under: Element | null = null;
beforeEach(() => {
  resetPoint();
  under = null;
  document.elementsFromPoint = () => (under ? [under] : []);
  Element.prototype.scrollIntoView = () => {}; // jsdom scrolls nothing
});
afterEach(() => {
  act(resetPoint);
  Reflect.deleteProperty(document, "elementsFromPoint");
  Reflect.deleteProperty(Element.prototype, "scrollIntoView");
});

/** A meeting card with a button on the page; jsdom draws nothing, so both say their size themselves. */
function card(): HTMLButtonElement {
  const section = document.createElement("section");
  section.innerHTML = "<h2>Next meeting</h2><button>Join</button>";
  const button = section.querySelector("button") as HTMLButtonElement;
  section.getBoundingClientRect = () => new DOMRect(10, 10, 300, 200);
  button.getBoundingClientRect = () => new DOMRect(20, 60, 80, 30);
  document.querySelector("#content")?.append(section);
  under = button;
  return button;
}

async function started() {
  await screen.findByRole("button", { name: "Suggest a change" }); // in the footer: it can be offered
  card(); // from the keyboard it begins with what lies in the middle
  await userEvent.keyboard("{Control>}{Shift>}U{/Shift}{/Control}");
  return bar();
}
async function written(words = "Larger letters. I sit far away.") {
  await started();
  await userEvent.keyboard("{Enter}");
  const field = within(await sheet()).getByRole("textbox", { name: "What should be different?" });
  await userEvent.type(field, words);
  return field;
}

it("is offered nowhere once it is switched off", async () => {
  const { calls } = mockApi(
    answers({ "/api/suggest/ready": { ready: false, reason: "Switched off", settings: null } }),
  );
  renderAt("/");
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/api/suggest/ready"))).toBe(true));
  await userEvent.keyboard("{Control>}{Shift>}U{/Shift}{/Control}");
  expect(screen.queryByRole("button", { name: "Suggest a change" })).toBeNull();
  await userEvent.keyboard("{Control>}k{/Control}");
  const search = await screen.findByRole("combobox", { hidden: true });
  await userEvent.type(search, "suggest");
  expect(screen.queryByRole("option", { name: /Suggest a change|Your suggestions/, hidden: true })).toBeNull();
  expect(point().stage).toBe("off");
});

it("says in the list what to choose while nothing can be sent, and offers it as soon as a tracker is chosen", async () => {
  const reason = "No tracker is chosen for your suggestions. Choose one in Settings.";
  let tracker: string | null = null;
  const { calls } = mockApi(
    answers({
      "/api/suggest/ready": () =>
        tracker
          ? { ready: true, tracker: "Issues", project: "heinzel" }
          : { ready: false, reason, settings: "suggest" },
      "/api/suggest/list": { suggestions: [item], problem: null },
      "/api/system/config/show": () => ({
        files: [],
        settings: [
          {
            section: "suggest",
            key: "tracker",
            value: tracker,
            source: tracker ? "user" : "default",
            env: "HZ_SUGGEST__TRACKER",
            default: null,
            description: "The connector that takes what you suggest.",
            section_title: "Suggest a change",
            json_schema: {
              title: "Tracker",
              anyOf: [{ type: "string" }, { type: "null" }],
              "x-live": true,
              "x-options": { source: "values", values: ["issues"], labels: { issues: "Issues" }, free: false },
            },
          },
        ],
      }),
      "/api/system/config/set": () => {
        tracker = "issues";
        return "config.toml";
      },
    }),
  );
  const { client, router } = renderAt("/?panel=suggestions");
  const list = await screen.findByRole("dialog", { name: "Your suggestions" });
  expect(await within(list).findByRole("listitem")).toHaveTextContent(/^Larger letters/); // what was sent before stays
  expect(within(list).getByRole("status").textContent).toBe(reason);
  expect(within(list).queryByRole("button", { name: "Suggest a change" })).toBeNull();
  await expectAccessible(list);

  await userEvent.click(within(list).getByRole("link", { name: "Open Settings" }));
  expect(router.state.location.search).toBe("?settings=suggest");
  await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Tracker" }), "Issues");
  await waitFor(() => expect(client.getQueryData(keys.suggest.ready)).toMatchObject({ ready: true }));
  await screen.findByRole("button", { name: "Suggest a change", hidden: true }); // in the footer, without a restart
  act(startPointing);
  expect(point().stage).toBe("pick"); // nothing is left to ask
  const saved = calls.find((call) => call.url.includes("/api/system/config/set"));
  expect(saved?.url).toContain("key=suggest.tracker&value=issues");
});

it("offers Settings only where they help", async () => {
  const reason = "Heinzel was updated: restart it, then suggest a change.";
  mockApi(answers({ "/api/suggest/ready": { ready: false, reason, settings: null } }));
  renderAt("/?panel=suggestions");
  const list = await screen.findByRole("dialog", { name: "Your suggestions" });
  expect(await within(list).findByText(reason)).toBeInTheDocument();
  expect(within(list).queryByRole("link")).toBeNull();
  expect(within(list).queryByRole("button", { name: "Suggest a change" })).toBeNull();
});

it.each([
  ["counts once it can be offered", true, () => {}, "pick"],
  ["is forgotten after another key", true, () => userEvent.keyboard("{Escape}"), "off"],
  ["is forgotten after a click", true, () => userEvent.click(document.body), "off"],
  ["starts nothing when it can't be offered", false, () => {}, "off"],
] as const)("the shortcut pressed before the answer %s", async (_, ready, then, stage) => {
  let answer = (_body: unknown) => {};
  const asked = new Promise((resolve) => {
    answer = resolve;
  });
  const { calls } = mockApi(
    answers({ "/api/suggest/ready": () => asked, "/api/suggest/list": { suggestions: [], problem: null } }),
  );
  const { client } = renderAt("/");
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/api/suggest/ready"))).toBe(true));
  await userEvent.keyboard("{Control>}{Shift>}U{/Shift}{/Control}");
  expect(point().stage).toBe("off");
  await then();
  answer({ ready, reason: ready ? null : "No tracker", tracker: "ACME Tracker", project: "ACME" });
  await waitFor(() => expect(client.getQueryState(keys.suggest.ready)?.status).toBe("success"));
  await act(async () => {});
  expect(point().stage).toBe(stage);
});

it("starts from the footer, the search and the app's menu, and Escape ends it", async () => {
  mockApi(answers());
  renderAt("/");
  await userEvent.click(await screen.findByRole("button", { name: "Suggest a change" }));
  await expectAccessible(await bar());
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog", { name: "Pick what should be different" })).toBeNull();

  await userEvent.keyboard("{Control>}k{/Control}");
  await userEvent.type(await screen.findByRole("combobox", { hidden: true }), "suggest a change{Enter}");
  await bar();
  await userEvent.keyboard("{Escape}");
  await userEvent.click(screen.getByRole("button", { name: /Mira/ }));
  expect(screen.getByRole("menuitem", { name: "Your suggestions" })).toHaveAttribute("href", "/?panel=suggestions");
  await userEvent.click(screen.getByRole("menuitem", { name: /^Suggest a change/ }));
  await bar();
});

it("points without pressing: the page hears neither the pointer nor the arrows", async () => {
  mockApi(answers());
  renderAt("/");
  const picker = await started();
  const heard = vi.fn();
  const button = under as HTMLButtonElement;
  for (const type of ["pointerdown", "mousedown", "click"]) button.addEventListener(type, heard);
  const said = within(picker).getByRole("status");

  fireEvent.pointerMove(button, { pointerType: "mouse", clientX: 5, clientY: 5 });
  await waitFor(() => expect(said).toHaveTextContent("Join (in Next meeting)"));
  await userEvent.keyboard("{ArrowUp}");
  expect(said.textContent).toMatch(/Next meeting$/);
  await userEvent.keyboard("{ArrowDown}");
  expect(said).toHaveTextContent("Join (in Next meeting)");

  fireEvent.pointerDown(button, { pointerType: "mouse", button: 0 });
  fireEvent.mouseDown(button);
  fireEvent.pointerUp(button, { pointerType: "mouse", button: 0 });
  fireEvent.click(button);
  await sheet();
  expect(heard).not.toHaveBeenCalled();
  expect(point().draft?.place.element).toBe("Join (in Next meeting)");
  fireEvent.click(button);
  expect(heard).toHaveBeenCalledTimes(1); // with the picker gone the page works as before
});

it("reaches everything with the keys alone, and none of them reaches the page", async () => {
  mockApi(answers());
  renderAt("/");
  const picker = await started();
  const join = under as HTMLButtonElement;
  const leave = document.createElement("button");
  leave.textContent = "Leave";
  leave.getBoundingClientRect = () => new DOMRect(110, 60, 80, 30);
  join.after(leave);
  const said = within(picker).getByRole("status");
  await userEvent.keyboard("{ArrowRight}");
  expect(said).toHaveTextContent("Leave (in Next meeting)");
  await userEvent.keyboard("{ArrowRight}"); // there is nothing beside it
  expect(said).toHaveTextContent("Leave (in Next meeting)");
  await userEvent.keyboard("{ArrowUp}{ArrowDown}{ArrowLeft}");
  expect(said).toHaveTextContent("Join (in Next meeting)");
  await userEvent.keyboard("{ArrowUp}{ArrowLeft}{ArrowRight}{ArrowDown}"); // away and back, then to the first inside

  const list = within(picker).getByRole("button", { name: "Your suggestions" });
  const end = within(picker).getByRole("button", { name: "End" });
  await userEvent.tab();
  expect(list).toHaveFocus();
  await userEvent.tab();
  expect(end).toHaveFocus();
  await userEvent.tab();
  expect(list).toHaveFocus(); // round in the bar, never into the page
  await userEvent.tab({ shift: true });
  expect(end).toHaveFocus();

  const heard = vi.fn();
  for (const type of ["keydown", "keyup", "click"]) leave.addEventListener(type, heard);
  leave.focus(); // something on the page took the focus
  await userEvent.keyboard(" a{Tab}");
  expect(list).toHaveFocus();
  leave.focus();
  await userEvent.keyboard("{Enter}");
  await sheet();
  expect(heard).not.toHaveBeenCalled();
});

it("marks with the first tap and chooses with the second", async () => {
  mockApi(answers());
  renderAt("/");
  const picker = await started();
  const button = under as HTMLButtonElement;
  const tap = (to = 0) => {
    fireEvent.pointerDown(button, { pointerType: "touch", clientX: 0, clientY: 0 });
    fireEvent.pointerMove(button, { pointerType: "touch", clientX: 0, clientY: to });
    fireEvent.pointerUp(button, { pointerType: "touch", clientX: 0, clientY: to });
  };
  const other = card();
  other.textContent = "Leave";
  tap(40); // a finger that moves scrolls the page: nothing else is marked
  expect(within(picker).getByRole("status")).not.toHaveTextContent("Leave");
  tap();
  await waitFor(() => expect(within(picker).getByRole("status")).toHaveTextContent("Leave (in Next meeting)"));
  expect(within(picker).getByRole("button", { name: "This one" })).toBeEnabled();
  expect(point().stage).toBe("pick");
  tap();
  await sheet();
});

it("sends the words and all that goes along, and says where the issue is", async () => {
  const { calls } = mockApi(answers());
  renderAt("/");
  await written();
  const dialog = await sheet();
  await within(dialog).findByText(/could not be taken/); // jsdom draws no picture: the words go without it
  await expectAccessible(dialog);
  // All of it in short without opening anything; behind it the whole, with the title the issue gets.
  const short = within(dialog).getByText(/^Goes along: /);
  expect(short).toHaveTextContent(/^Goes along: Today, the button “Join \(in Next meeting\)”, version 0\.9\.99/);
  expect(short.closest("details")).not.toHaveAttribute("open");
  expect(within(dialog).getByText("Title").nextSibling).toHaveTextContent(/^Larger letters$/);
  const goes = within(dialog).getByText(
    "It goes to ACME Tracker and nowhere else. The bell tells you when it is done or declined.",
  );
  expect(goes).toBeVisible(); // beside Send, without opening anything
  await userEvent.click(within(dialog).getByRole("radio", { name: "Bug" }));
  const asksAgain = vi.spyOn(QueryClient.prototype, "invalidateQueries");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send" }));

  await screen.findByText("Sent. The bell tells you when it is done or declined.");
  expect(screen.getByRole("link", { name: "Open it" })).toHaveAttribute("href", sent.url);
  const request = calls.find((call) => call.url.endsWith("/api/suggest/send"));
  expect(await request?.json()).toEqual({
    text: "Larger letters. I sit far away.",
    title: "Larger letters",
    kind: "bug",
    page: "Today",
    element: expect.any(String),
    window: `${window.innerWidth} x ${window.innerHeight}`,
    theme: expect.stringMatching(/^(dark|light)$/),
    picture: null,
    to_tracker: "acme-tracker", // what the page said, so that nothing goes elsewhere
    to_project: "ACME",
  });
  expect(point().draft).toBeNull();
  expect(sessionStorage.getItem("hz.point.draft")).toBeNull();
  // The page of the plugin that took it asks again: "Open it" finds it there.
  expect(asksAgain).toHaveBeenCalledWith({ queryKey: ["view-data"] });
});

it.each([
  ["smoothly", false, "smooth"],
  ["at once with reduced motion", true, "instant"],
] as const)("brings what goes along into sight %s when it unfolds, also with the keys", async (_, calm, behavior) => {
  mockApi(answers());
  renderAt("/");
  await written();
  const media = window.matchMedia;
  const asked = vi
    .spyOn(window, "matchMedia")
    .mockImplementation((query) =>
      query.includes("reduced-motion") ? ({ matches: calm } as MediaQueryList) : media(query),
    );
  const seen = vi.spyOn(Element.prototype, "scrollIntoView");
  onTestFinished(() => {
    asked.mockRestore();
    seen.mockRestore();
  });
  const short = within(await sheet()).getByText(/^Goes along: /);
  const list = short.closest("details") as HTMLDetailsElement;
  const toggle = async (open: boolean) => {
    list.open = open; // what the browser does for a click, Enter and Space alike; it then says `toggle`
    await waitFor(() => expect(list.open).toBe(open));
    fireEvent(list, new Event("toggle"));
  };
  await toggle(true);
  expect(seen.mock.contexts).toContain(list);
  expect(seen).toHaveBeenCalledWith({ block: "nearest", behavior });
  expect(within(list).getByText("Part").nextElementSibling).toHaveTextContent("Join");
  seen.mockClear();
  await toggle(false);
  expect(seen).not.toHaveBeenCalled();
});

it("sends nothing elsewhere than it said, shows the new place, and sends there with the next press", async () => {
  let goes = { ready: true, tracker: "ACME Tracker", adapter: "acme-tracker", project: "ACME" };
  const refusal = "It would go to Other, project heinzel, now. Press Send again and it goes there.";
  const bodies: Record<string, unknown>[] = [];
  mockApi(
    answers({
      "/api/suggest/ready": () => goes,
      "/api/suggest/send": async (request: Request) => {
        const body = await request.json();
        bodies.push(body);
        return body.to_tracker === goes.adapter ? sent : { status: 400, body: { error: refusal } };
      },
    }),
  );
  renderAt("/");
  const field = await written();
  goes = { ready: true, tracker: "Other", adapter: "other", project: "heinzel" }; // in a terminal, meanwhile
  const press = async () => userEvent.click(within(await sheet()).getByRole("button", { name: "Send" }));
  const seen = vi.spyOn(Element.prototype, "scrollIntoView");
  await press();
  expect(await screen.findByRole("alert")).toHaveTextContent(`Not sent: ${refusal}`);
  expect(seen.mock.contexts).toContain(screen.getByRole("alert")); // on a phone it lies below the fold
  expect(field).toHaveValue("Larger letters. I sit far away.");
  expect(within(await sheet()).getByText(/^It goes to Other and nowhere else/)).toBeVisible();
  await press();
  await screen.findByText(/^Sent\. /);
  expect(bodies.map(({ to_tracker, to_project }) => [to_tracker, to_project])).toEqual([
    ["acme-tracker", "ACME"],
    ["other", "heinzel"],
  ]);
});

it("says in the app's own words when no tracker is chosen any more, and keeps the draft", async () => {
  const reason = "No tracker is chosen for your suggestions. Choose one in Settings.";
  let goes: object = { ready: true, tracker: "ACME Tracker", adapter: "acme-tracker", project: "ACME" };
  mockApi(
    answers({
      "/api/suggest/ready": () => goes,
      "/api/suggest/send": { status: 400, body: { error: "No tracker …: choose one with `hz system config set …`." } },
    }),
  );
  renderAt("/");
  const field = await written();
  goes = { ready: false, reason, settings: "suggest" };
  await userEvent.click(within(await sheet()).getByRole("button", { name: "Send" }));
  expect((await screen.findByRole("alert")).textContent).toBe(`Not sent: ${reason}`);
  expect(field).toHaveValue("Larger letters. I sit far away.");
  expect(screen.queryByText(/^It goes to /)).toBeNull();
});

it("keeps a refused draft through setup and never sends it by itself", async () => {
  const reason = "Set up Board in Settings before sending suggestions.";
  let goes: object = { ready: true, tracker: "Board", adapter: "board", project: "ACME" };
  const { calls } = mockApi(
    answers({
      "/api/suggest/ready": () => goes,
      "/api/suggest/send": { status: 400, body: { error: reason } },
    }),
  );
  const { router, client } = renderAt("/");
  await written("Keep the clock");
  goes = { ready: false, reason, tracker: "Board", settings: "acme" };
  await userEvent.click(within(await sheet()).getByRole("button", { name: "Send" }));
  await userEvent.click(await screen.findByRole("link", { name: "Set up Board" }));
  expect(router.state.location.search).toBe("?settings=acme");
  expect(point().draft?.text).toBe("Keep the clock");
  await screen.findByRole("dialog", { name: "Settings" });
  goes = { ready: true, tracker: "Board", adapter: "board", project: "ACME" };
  await act(() => client.invalidateQueries({ queryKey: keys.suggest.ready }));
  await userEvent.keyboard("{Escape}");
  await userEvent.keyboard("{Control>}{Shift>}U{/Shift}{/Control}");
  expect(within(await sheet()).getByRole("textbox")).toHaveValue("Keep the clock");
  expect(calls.filter((call) => call.url.includes("/suggest/send"))).toHaveLength(1);
});

it("says when the picture is missing", async () => {
  mockApi(answers({ "/api/suggest/send": { ...sent, picture: "missing", problem: "No room for files" } }));
  renderAt("/");
  await written();
  await userEvent.click(within(await sheet()).getByRole("button", { name: "Send" }));
  await screen.findByText("Sent as ACME-1, but without the picture: No room for files");
});

it("keeps everything typed after an error, a closed sheet and a reload", async () => {
  mockApi(answers({ "/api/suggest/send": { status: 400, body: { error: "The tracker is full." } } }));
  renderAt("/");
  const field = await written();
  await userEvent.click(within(await sheet()).getByRole("button", { name: "Send" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Not sent: The tracker is full.");
  expect(field).toHaveValue("Larger letters. I sit far away.");

  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog", { name: "Suggest a change" })).toBeNull();
  await userEvent.keyboard("{Control>}{Shift>}U{/Shift}{/Control}");
  expect(within(await sheet()).getByRole("textbox")).toHaveValue("Larger letters. I sit far away.");
  expect(JSON.parse(sessionStorage.getItem("hz.point.draft") ?? "{}").text).toBe("Larger letters. I sit far away.");
  forgetDrafts(); // signed out
  expect(sessionStorage.getItem("hz.point.draft")).toBeNull();
});

it("says after a reload or a lost connection that it may have arrived, until there is an answer", async () => {
  let answer: (value: unknown) => void = () => {};
  mockApi(answers({ "/api/suggest/send": () => new Promise((resolve) => (answer = resolve)) }));
  renderAt("/");
  await written();
  const press = async () => userEvent.click(within(await sheet()).getByRole("button", { name: "Send" }));
  await press();
  act(reloadPoint);
  const lost = "No answer came. Look first whether it arrived: in your suggestions or in your tracker.";
  expect(await within(await sheet()).findByRole("alert")).toHaveTextContent(lost);
  expect(within(await sheet()).getByRole("textbox")).toHaveValue("Larger letters. I sit far away.");
  await userEvent.keyboard("{Escape}");
  await userEvent.keyboard("{Control>}{Shift>}U{/Shift}{/Control}"); // closed and opened, it still says so
  expect(within(await sheet()).getByRole("alert")).toHaveTextContent(lost);

  await press();
  expect(screen.queryByRole("alert")).toBeNull();
  answer({ status: 400, body: { error: "The tracker is full." } });
  expect(await screen.findByRole("alert")).toHaveTextContent("Not sent: The tracker is full.");
  act(reloadPoint); // answered: nothing is on its way, so nothing opens by itself
  expect(point().stage).toBe("off");
  expect(point().draft?.text).toBe("Larger letters. I sit far away.");
});

it("sends once, however often Send is pressed", async () => {
  let answer: (value: unknown) => void = () => {};
  const { calls } = mockApi(answers({ "/api/suggest/send": () => new Promise((resolve) => (answer = resolve)) }));
  renderAt("/");
  await written();
  const button = within(await sheet()).getByRole("button", { name: "Send" });
  await userEvent.click(button);
  await userEvent.click(button);
  await userEvent.keyboard("{Control>}{Enter}{/Control}");
  answer(sent);
  await screen.findByText(/^Sent\. /);
  expect(calls.filter((call) => call.url.endsWith("/api/suggest/send"))).toHaveLength(1);
});

it("shows how each suggestion stands, in plain words, and opens it", async () => {
  mockApi(
    answers({
      "/api/suggest/list": {
        problem: "This is how they stood before. Your tracker did not answer now: The tracker is away.",
        suggestions: [
          item,
          { ...item, key: "ACME-2", title: "A quiet bell", kind: "bug", ...closed, done: true },
          {
            ...item,
            key: "ACME-3",
            title: "Seconds",
            ...closed,
            done: true,
            released_in: "1.4.0",
            outcome: "They tick.",
          },
          { ...item, key: "ACME-4", title: "No way", url: "javascript:alert(1)", state: "" },
          { ...item, key: "ACME-5", title: "A pony", ...closed, state: "not_planned", released_in: "1.4.0" },
          { ...item, key: "OLD-1", title: "Went elsewhere", state: "open", unfollowed: "moved" },
          { ...item, key: "OLD-2", title: "Long ago", state: "open", unfollowed: "older" },
        ],
      },
    }),
  );
  const { router } = renderAt("/?panel=suggestions");
  const list = await screen.findByRole("dialog", { name: "Your suggestions" });
  const rows = await within(list).findAllByRole("listitem");
  expect(rows.map((row) => row.textContent)).toEqual([
    expect.stringMatching(/^Larger lettersBeing worked onWishSent /),
    expect.stringMatching(/^A quiet bellDoneBugSent /),
    expect.stringMatching(/^SecondsThey tick\.Done, in 1\.4\.0WishSent /),
    expect.stringMatching(/^No wayNot started yetWishSent /),
    expect.stringMatching(/^A ponyNot plannedWishSent \D*\d+\D*Open$/),
    expect.stringMatching(/^Went elsewhereNot started yetWishSent .*Not followed any moreOpen$/),
    expect.stringMatching(/^Long agoNot started yetWishSent .*Sent with an older hzOpen$/),
  ]);
  expect(within(list).getByRole("status").textContent).toBe(
    "This is how they stood before. Your tracker did not answer now: The tracker is away.",
  );
  expect(
    within(list)
      .getAllByRole("link")
      .map((link) => link.getAttribute("href")),
  ).toEqual(Array(6).fill("https://acme.invalid/ACME-1"));
  await expectAccessible(list);
  await userEvent.click(within(list).getByRole("button", { name: "Suggest a change" }));
  await bar();
  expect(router.state.location.search).toBe("");
});

it("opens a web address outside, a path inside, and nothing else", () => {
  expect(wayTo("https://acme.invalid/1")).toEqual({ href: "https://acme.invalid/1" });
  expect(wayTo("/plugins/issues?open=1")).toEqual({ to: "/plugins/issues?open=1" });
  for (const url of [
    "javascript:alert(1)",
    "//evil.example",
    "bd-12",
    "file:///etc/hosts",
    "",
    "/\\acme.invalid",
    "/\t/acme.invalid",
  ])
    expect(wayTo(url)).toBeNull();
});

it("leads from the start to what was suggested before", async () => {
  mockApi(answers({ "/api/suggest/list": { problem: null, suggestions: [item] } }));
  const { router } = renderAt("/");
  const picker = await started();
  await userEvent.click(within(picker).getByRole("button", { name: "Your suggestions" }));
  const list = await screen.findByRole("dialog", { name: "Your suggestions" });
  expect(within(list).getByRole("link", { name: "Open" })).toHaveAttribute("target", "_blank");
  expect(point().stage).toBe("off");
  expect(router.state.location.search).toBe("?panel=suggestions");
});

it("starts nothing new while a suggestion is on its way", () => {
  setPoint({ stage: "write", sending: true });
  startPointing();
  expect(point().stage).toBe("write");
});
