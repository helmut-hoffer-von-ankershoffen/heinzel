// The alert screen (ADR 0245): one screen for everything, three answers, and no press that was meant for something
// else. Made-up data: Helmi watches the topic #mood, Pip a price.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { Profiler } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { renderPage } from "@/test/heinzelPage";
import { pip, unsaid } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { AlertRights } from "./AlertRights";
import { AlertScreen, SHIELD_MS } from "./AlertScreen";
import { type AlertsUp, type AlertView, nextLook } from "./queries";

const alert = (more: Partial<AlertView> = {}): AlertView => ({
  alert_id: "alert-1",
  screen: null,
  counts: null,
  right_id: "right-1",
  session_id: pip,
  name: "Helmi",
  appearance: { age: "grown", build: "regular", beard: null, hat: "teal", shirt: null, accessories: [], ...unsaid },
  key: "topic:mood",
  what: "New in #mood",
  title: "#mood",
  line: "a bit tired, but content",
  writer: "Nele",
  opens: "topic:mood",
  route: "/heinzel/topic/mood",
  at: "2026-03-04T06:25:00Z",
  notice: "notice-1",
  before: [],
  more: 0,
  ...more,
});
const second = alert({
  alert_id: "alert-2",
  right_id: "right-2",
  title: "Price",
  line: "",
  writer: null,
  notice: null,
});

function show(...up: AlertView[]) {
  let now = up;
  let failing = false;
  let hideTitles = false;
  const presses: unknown[] = [];
  const answers: { alert_ids: string[]; answer: string }[] = [];
  // Test the first commit that exposes the page, before deferred effects can catch up.
  let onShield: (() => void) | undefined;
  const page = {
    ...mockApi({
      "/api/heinzel/alerts": () => {
        if (failing) throw new TypeError("Failed to fetch");
        return { up: now, next: null, hide_titles: hideTitles } satisfies AlertsUp;
      },
      "/api/heinzel/press-alert-button": async (request: Request) => {
        presses.push(await request.clone().json());
        now = now.map((item) => ({ ...item, counts: { values: [3], version: 1 } }));
        return { up: now, next: null, hide_titles: hideTitles };
      },
      "/api/heinzel/answer-alerts": async (request: Request) => {
        const said = (await request.clone().json()) as { alert_ids: string[]; answer: string; also_later?: string[] };
        answers.push(said);
        const ids = [...said.alert_ids, ...(said.also_later ?? [])];
        if (!ids.every((id) => now.some((each) => each.alert_id === id))) throw new Error("Alert changed");
        now = now.filter((each) => !ids.includes(each.alert_id));
        return { up: now, next: null };
      },
      "/api/heinzel/end-alert-right": () => {
        now = [];
        return { session_id: pip, rights: [] };
      },
      "/api/system/notify/ack": { delivered: ["notice-1"] },
    }),
    ...renderPage(
      <>
        <button type="button">Under it</button>
        <Profiler
          id="shield"
          onRender={() => {
            if (onShield && screen.queryByTestId("alert-shield")) {
              onShield();
              onShield = undefined;
            }
          }}
        >
          <AlertScreen />
        </Profiler>
      </>,
    ),
  };
  return {
    ...page,
    atFirstShield: (probe: () => void) => {
      onShield = probe;
    },
    answers,
    presses,
    come: (...more: AlertView[]) => (now = more),
    fail: (now: boolean) => (failing = now),
    hideTitles: () => {
      hideTitles = true;
    },
  };
}
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const screenUp = () => screen.findByRole("alertdialog");
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  sessionStorage.setItem("hz.token", "test-token");
});
afterEach(() => {
  vi.useRealTimers();
  document.querySelector("[data-made-up]")?.remove();
});

it("shows who has something, quotes the writer, and says it was seen", async () => {
  const { calls } = show(alert());
  const up = await screenUp();
  expect(up).toHaveAccessibleName("Helmi has something for you");
  expect(up).toHaveTextContent("Nele writes:“a bit tired, but content”");
  await waitFor(() => expect(calls.some(({ url }) => url.includes("ack") && url.includes("notice-1"))).toBe(true));
  await expectAccessible(up);
});

it("lists what several people wrote in one topic, each under its own name", async () => {
  const before = [
    { writer: "Ada", line: "wide awake", at: "2026-03-04T06:24:40Z" },
    { writer: "Pip", line: "<b>hungry</b>", at: "2026-03-04T06:24:20Z" },
  ];
  show(alert({ before, more: 2 }));
  const up = await screenUp();
  const lines = within(up)
    .getAllByRole("listitem")
    .map((each) => each.textContent);
  expect(lines.slice(1)).toEqual([
    "Nele: “a bit tired, but content”",
    "Ada: “wide awake”",
    "Pip: “<b>hungry</b>”",
    "and 2 more",
  ]);
  expect(within(up).getAllByText("#mood")).toHaveLength(1);
  await expectAccessible(up);
});

it("chooses no button and takes no press for the first 700 ms", async () => {
  const { answers } = show(alert());
  const up = await screenUp();
  expect(up).toHaveFocus();
  for (const name of ["Open", "Later", "Got it"]) press(name);
  expect(answers).toEqual([]);
  await wait(SHIELD_MS);
  press("Got it");
  await waitFor(() => expect(answers).toEqual([{ alert_ids: ["alert-1"], answer: "got-it" }]));
});

it("offers a ten-minute snooze and no subscription controls on a one-off timer", async () => {
  const { answers } = show(alert({ key: "timer:focus", title: "Time’s up", line: "Focus time is up", writer: null }));
  const up = await screenUp();
  expect(up).toHaveTextContent("Focus time is up");
  expect(
    within(up)
      .getAllByRole("button")
      .map((each) => each.textContent),
  ).toEqual(["+10 min", "Got it", "Open"]);
  await wait(SHIELD_MS);
  press("+10 min");
  await waitFor(() => expect(answers).toEqual([{ alert_ids: ["alert-1"], answer: "later" }]));
});

it("submits a selected snooze only on its own button and resets it with the alert", async () => {
  const options = { html: "", detail: "<b>Stretch now</b>", choose_snooze: true, show_open: false, counters: [] };
  const page = show(alert({ alert_id: "one.version", screen: options }));
  const up = await screenUp();
  expect(within(up).getByText(options.detail).tagName).toBe("P");
  expect(within(up).queryByRole("button", { name: "Open" })).toBeNull();
  const select = () => within(up).getByRole("combobox", { name: "Snooze duration" });
  expect(select()).toBeDisabled();
  await wait(SHIELD_MS);
  fireEvent.change(select(), { target: { value: "30" } });
  expect(page.answers).toEqual([]);
  page.come(alert({ alert_id: "two.version", screen: options }));
  await act(async () => {
    window.dispatchEvent(new Event("hz:notices"));
  });
  await waitFor(() => expect(select()).toHaveValue("10"));
  expect(select()).toBeDisabled();
  await wait(SHIELD_MS);
  fireEvent.change(select(), { target: { value: "5" } });
  press("Snooze");
  await waitFor(() => expect(page.answers).toEqual([{ alert_ids: ["two.version"], answer: "later", minutes: 5 }]));
});

it("contains the report in a scriptless opaque frame and removes it when veiled", async () => {
  const html = "<table><tr><td>Private total</td></tr></table>";
  const page = show(
    alert({ screen: { html, counters: [], detail: "Read the totals", choose_snooze: false, show_open: true } }),
  );
  const up = await screenUp();
  const frame = within(up).getByTitle("#mood");
  expect(frame).toHaveAttribute("sandbox", "");
  expect(frame).toHaveAttribute("referrerpolicy", "no-referrer");
  expect(frame.getAttribute("srcdoc")).toContain("default-src 'none'");
  expect(frame.getAttribute("srcdoc")).toContain(html);
  expect(within(up).getByText("Read the totals")).toBeVisible();
  expect(within(up).getByRole("button", { name: "Got it" })).toBeVisible();
  page.hideTitles();
  await act(async () => {
    window.dispatchEvent(new Event("hz:notices"));
  });
  await waitFor(() => expect(up.querySelector("iframe")).toBeNull());
});

it("veils the extra detail and selector when titles are hidden", async () => {
  const page = show(
    alert({ screen: { html: "", detail: "Stretch now", choose_snooze: true, show_open: false, counters: [] } }),
  );
  const up = await screenUp();
  expect(within(up).getByText("Stretch now")).toBeVisible();
  page.hideTitles();
  await act(async () => {
    window.dispatchEvent(new Event("hz:notices"));
  });
  await waitFor(() => expect(within(up).queryByText("Stretch now")).toBeNull());
  expect(within(up).queryByRole("combobox")).toBeNull();
  expect(within(up).queryByText("#mood")).toBeNull();
  expect(within(up).getByRole("button", { name: "Later" })).toHaveAttribute("aria-disabled", "true");
});

it("keeps the page under it from the presses right after it closed", async () => {
  const { atFirstShield } = show(alert());
  await screenUp();
  const under = screen.getByText("Under it");
  const swallowed = (key: string) => {
    const event = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true });
    under.dispatchEvent(event);
    return event.defaultPrevented;
  };
  let firstKey: boolean | undefined;
  atFirstShield(() => {
    firstKey = swallowed("Enter");
  });
  await wait(SHIELD_MS);
  press("Later");
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  expect(screen.getByTestId("alert-shield")).toBeInTheDocument();
  expect(firstKey).toBe(true);
  expect(swallowed("Enter")).toBe(true);
  expect(swallowed(" ")).toBe(true);
  expect(swallowed("Tab")).toBe(false);
  await wait(SHIELD_MS);
  expect(screen.queryByTestId("alert-shield")).toBeNull();
  expect(swallowed("Enter")).toBe(false);
});

it("opens the place of one and puts the others off, so that they do not cover it", async () => {
  const { answers, router } = show(alert(), second);
  const up = await screenUp();
  expect(within(up).getAllByRole("listitem")).toHaveLength(2);
  await wait(SHIELD_MS);
  press("Open: #mood");
  await waitFor(() => expect(answers).toEqual([{ alert_ids: ["alert-1"], answer: "open", also_later: ["alert-2"] }]));
  await waitFor(() => expect(router.state.location.pathname).toBe("/heinzel/topic/mood"));
});

it.each([0, 1])("keeps both alerts and the current page when displayed item %i has changed", async (index) => {
  const items = [alert(), second];
  const { answers, come, router } = show(...items);
  const path = router.state.location.pathname;
  await screenUp();
  await wait(SHIELD_MS);
  come(...items.map((item, i) => (i === index ? { ...item, alert_id: "new.version", title: "Updated" } : item)));
  press("Open: #mood");
  await waitFor(() => expect(screen.getByText("Updated")).toBeVisible());
  expect(answers).toEqual([{ alert_ids: ["alert-1"], answer: "open", also_later: ["alert-2"] }]);
  expect(within(await screenUp()).getAllByRole("listitem")).toHaveLength(2);
  expect(router.state.location.pathname).toBe(path);
});

it("stays the top one when the browser closes it on a second Escape", async () => {
  const { answers } = show(alert());
  const up = (await screenUp()) as HTMLDialogElement;
  const pressed = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
  act(() => void up.dispatchEvent(pressed));
  expect(pressed.defaultPrevented).toBe(true);
  expect(answers).toEqual([]);
  screen.getByText("Under it").focus();
  act(() => up.close()); // what the browser does then
  await waitFor(() => expect(up.open).toBe(true));
  expect(up).toHaveFocus();
  await wait(SHIELD_MS);
  fireEvent.keyDown(up, { key: "Escape" });
  await waitFor(() => expect(answers).toEqual([{ alert_ids: ["alert-1"], answer: "later" }]));
});

it.each(["card", "dialog", "question"])("waits while a %s asks for a yes", async (kind) => {
  const asks = document.createElement(kind === "dialog" ? "dialog" : "section");
  if (kind === "card") asks.setAttribute("data-asks-you", "");
  else if (kind === "dialog") asks.setAttribute("open", "");
  else {
    asks.setAttribute("role", "alertdialog");
    asks.setAttribute("aria-modal", "true");
  }
  asks.setAttribute("data-made-up", "");
  document.body.append(asks);
  const { calls } = show(alert());
  await waitFor(() => expect(calls.some(({ url }) => url.includes("/heinzel/alerts"))).toBe(true));
  await wait(2_000);
  expect(screen.queryByText("Helmi has something for you")).toBeNull();
  expect(calls.some(({ url }) => url.includes("ack"))).toBe(false);
  asks.remove();
  await wait(600);
  expect(await screenUp()).toBeVisible();
});

it("goes to an alert's place when the Mac app's own window says Open", async () => {
  const { router } = show(alert());
  await screenUp();
  const say = (route: unknown) =>
    act(() => void window.dispatchEvent(new CustomEvent("hz:alert-open", { detail: { route } })));
  const before = router.state.location.pathname;
  say("//elsewhere.example");
  say(7);
  expect(router.state.location.pathname).toBe(before);
  say("/heinzel/topic/mood");
  expect(router.state.location.pathname).toBe("/heinzel/topic/mood");
});

it("leaves the alerts to the Mac app's window where the app has one", async () => {
  vi.stubGlobal("heinzelDesktop", { alertWindow: true });
  const { calls } = show(alert());
  await wait(1_000);
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(calls.some(({ url }) => url.includes("ack"))).toBe(false);
  vi.unstubAllGlobals();
});

it("rests its buttons again when a piece joins the topic that is up", async () => {
  const { come, answers } = show(alert());
  await screenUp();
  await wait(SHIELD_MS);
  come(
    alert({ line: "awake", at: "2026-03-04T06:26:00Z", before: [{ writer: "Ada", line: "tired", at: alert().at }] }),
  );
  act(() => void window.dispatchEvent(new CustomEvent("hz:notices")));
  await screen.findByText("“tired”");
  press("Got it");
  expect(answers).toEqual([]);
});

it("knows every place that sends a person's yes", () => {
  const src = join(__dirname, "..");
  const files = readdirSync(src, { recursive: true, encoding: "utf8" })
    .filter((file) => file.endsWith(".tsx") && !file.includes(".test."))
    .map((file) => ({ file, text: readFileSync(join(src, file), "utf8") }));
  const marked = files.filter(({ text }) => text.includes("data-asks-you=") && !text.includes("asksSomething"));
  const cards = marked.map(({ file }) => file.replace(/^.*\/|\.tsx$/g, ""));
  const sends = /chat\/confirm"|answer-(ask|data-question|web-search)"|useAnswer(Ask|Data|Web|Made)\w*\(/;
  const without = files
    .filter(({ file, text }) => sends.test(text) && !marked.some((each) => each.file === file))
    .filter(({ text }) => !cards.some((card) => text.includes(`<${card}`)) && !text.includes("<ConfirmDialog"))
    .map(({ file }) => file);
  // Its cards are those of SessionCards, which gets the press handed down.
  expect(without).toEqual(["chat/DurableSession.tsx"]);
});

it("rests its buttons again when something new joins", async () => {
  const { come, answers } = show(alert());
  await screenUp();
  await wait(SHIELD_MS);
  come(second, alert());
  act(() => void window.dispatchEvent(new CustomEvent("hz:notices")));
  await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(2));
  press("Got it");
  expect(answers).toEqual([]);
});

it.each([
  ["one", [alert()]],
  ["several", [alert(), second]],
])("calls every button by the words one sees on it, with %s up", async (_, up) => {
  show(...up);
  const buttons = within(await screenUp()).getAllByRole("button");
  expect(buttons.length).toBeGreaterThan(3);
  for (const button of buttons)
    expect(button).toHaveAccessibleName(expect.stringContaining(button.textContent || "no words"));
});

it("stops these alerts from the screen itself", async () => {
  const { calls } = show(alert());
  await screenUp();
  await wait(SHIELD_MS);
  press("Stop these alerts: New in #mood");
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  expect(calls.some(({ url }) => url.includes("end-alert-right"))).toBe(true);
});

it("stays as it is when hz can't be told that its notice was seen", async () => {
  const lost = vi.fn();
  process.on("unhandledRejection", lost);
  try {
    show(alert());
    const answers = globalThis.fetch;
    const asked = vi.fn();
    vi.stubGlobal("fetch", async (request: Request) => {
      if (!request.url.includes("/system/notify/ack")) return answers(request);
      asked();
      throw new TypeError("fetch failed");
    });
    await screenUp();
    await waitFor(() => expect(asked).toHaveBeenCalled());
    await wait(SHIELD_MS);
    await new Promise((done) => setImmediate(done)); // Node names a lost promise after the task it was lost in
    expect(lost).not.toHaveBeenCalled();
    expect(screen.getByRole("alertdialog")).toBeVisible();
  } finally {
    process.off("unhandledRejection", lost);
  }
});

it("looks again by itself after a look that failed, so what came just then is not missed", async () => {
  const { come, fail, calls } = show();
  await waitFor(() => expect(calls.some(({ url }) => url.includes("/heinzel/alerts"))).toBe(true));
  come(alert());
  fail(true);
  act(() => void window.dispatchEvent(new CustomEvent("hz:notices")));
  await wait(25_000);
  expect(screen.queryByRole("alertdialog")).toBeNull();
  fail(false);
  await wait(11_000);
  expect(await screenUp()).toHaveTextContent("#mood");
});

it("looks again when one comes back, often while something is up, and else only when told", () => {
  const now = Date.parse("2026-03-04T06:00:00Z");
  expect(nextLook({ hide_titles: false, up: [], next: null }, now)).toBe(false);
  expect(nextLook({ hide_titles: false, up: [], next: "2026-03-04T06:10:00Z" }, now)).toBe(600_100);
  expect(nextLook({ hide_titles: false, up: [], next: "2026-05-04T06:10:00Z" }, now)).toBe(86_400_000);
  expect(nextLook({ hide_titles: false, up: [alert()], next: null }, now)).toBe(5_000);
});

it("says until when an alert asked for in the evening comes at any hour", async () => {
  const right = { right_id: "right-1", key: "topic:mood", what: "New in #mood", at_night: false, since: alert().at };
  const soon = new Date(Date.now() + 3_600_000).toISOString();
  mockApi({
    "/api/heinzel/alert-rights": {
      session_id: pip,
      rights: [
        { ...right, awake_until: soon },
        { ...right, right_id: "right-2", what: "New in #garden", awake_until: alert().at },
      ],
    },
  });
  renderPage(<AlertRights sessionId={pip} name="Helmi" />);
  expect(await screen.findByText("New in #garden")).toBeVisible();
  expect(screen.getAllByText(/^At any hour until /)).toHaveLength(1);
});

it("says which alert comes with a sound, and takes the sound back with a press", async () => {
  const right = { key: "topic:mood", at_night: false, awake_until: null, since: alert().at };
  let rights = [
    { ...right, right_id: "right-1", what: "New in #mood", with_sound: true },
    { ...right, right_id: "right-2", what: "New in #garden", with_sound: false },
  ];
  const pressed: unknown[] = [];
  mockApi({
    "/api/heinzel/alert-rights": () => ({ session_id: pip, rights }),
    "/api/heinzel/sound-alert-right": async (request: Request) => {
      const said = (await request.clone().json()) as { right_id: string; on: boolean };
      pressed.push(said);
      rights = rights.map((each) => (each.right_id === said.right_id ? { ...each, with_sound: said.on } : each));
      return { session_id: pip, rights };
    },
  });
  const { container } = renderPage(<AlertRights sessionId={pip} name="Helmi" />);
  const mood = await screen.findByRole("switch", { name: "With a sound: New in #mood" });
  expect(mood).toBeChecked();
  expect(screen.getByRole("switch", { name: "With a sound: New in #garden" })).not.toBeChecked();
  await expectAccessible(container);
  fireEvent.click(mood);
  await waitFor(() => expect(mood).not.toBeChecked());
  expect(pressed).toEqual([{ session_id: pip, right_id: "right-1", on: false }]);
});

it("lists on the Heinzel's page what it may bring up, and takes it back there", async () => {
  let rights = [{ right_id: "right-1", key: "topic:mood", what: "New in #mood", at_night: true, since: alert().at }];
  mockApi({
    "/api/heinzel/alert-rights": () => ({ session_id: pip, rights }),
    "/api/heinzel/end-alert-right": () => {
      rights = [];
      return { session_id: pip, rights };
    },
  });
  const { container } = renderPage(<AlertRights sessionId={pip} name="Helmi" />);
  expect(await screen.findByText("Also outside your working hours")).toBeVisible();
  await expectAccessible(container);
  press("Take it back: New in #mood");
  const left = await screen.findByText("To have an alert again, say so in the chat.");
  await waitFor(() => expect(left).toHaveFocus());
});

it("adds one on the visible alert only after the shield, without dismissing or snoozing it", async () => {
  const page = show(
    alert({
      screen: {
        detail: "",
        show_open: true,
        choose_snooze: false,
        html: "",
        counters: [
          {
            label: "Glasses",
            start: 2,
            buttons: [
              { label: "Drink", mode: "add", by: 1 },
              { label: "Reset", mode: "set", by: 0 },
            ],
          },
        ],
      },
      counts: { version: 0, values: [2] },
    }),
  );
  const up = await screenUp();
  const drink = within(up).getByRole("button", { name: "Drink +1" });
  expect(within(up).getByRole("button", { name: "Reset =0" })).toBeVisible();
  fireEvent.click(drink);
  expect(page.presses).toEqual([]);
  await wait(SHIELD_MS);
  fireEvent.click(drink);
  await waitFor(() => expect(within(up).getByText("3")).toBeVisible());
  expect(page.presses).toEqual([{ alert_id: "alert-1", counter: 0, button: 0, version: 0 }]);
  expect(page.answers).toEqual([]);
  page.hideTitles();
  await waitFor(() => expect(within(up).queryByText("Glasses")).toBeNull());
});
