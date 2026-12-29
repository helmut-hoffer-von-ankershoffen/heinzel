import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { api } from "@/api/client";
import { heardOf, livesHere, livesThere } from "@/api/there";
import { forgetInside, setInside } from "@/chat/inside/place";
import { base } from "@/test/chat";
import { ask, heinzelJobs, kuno, suggest } from "@/test/jobs";
import { eventStream, expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import type { Neighbour } from "@/workspaces/workspaces";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const nele = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
const connection = `ws-${"1".repeat(32)}`;
const at = `/api/there/${connection}/${nele}`;
const elsewhere: Neighbour = {
  ...{ id: nele, name: "Nele", workspace: "birch", connection, role: "", mood: "", because: "", look: null },
  ...{
    jobs: [],
    wakes: [],
    tags: [],
    follows: [],
    page: "",
    home: "https://birch.example.test",
    path: `/heinzel/${nele}`,
  },
  ...{ as_of: "2026-12-28T10:00:00Z", there: true, heard: null, chats: true },
};
const said = (id: string, seq: number, role: string, text: string) => ({
  ...{ id, seq, role, text, at: "2026-12-28T10:00:00Z", status: role === "user" ? "pending" : "completed" },
  ...{ origin: "web-device", changed: false, problem: "" },
});
const talk = (...messages: object[]) => ({
  ...{ session_id: nele, heinzel_id: nele, name: "Nele", state: "active", messages, has_more: false, last_seq: 9 },
  costs: {},
});
const gone = { status: 424, body: { error: "birch is not there now", code: "away" } };
const turn = `interactive-${"a".repeat(64)}`;
const path = (request: Request) => new URL(request.url).pathname;

function open(answers: Parameters<typeof mockApi>[0], one: () => Neighbour = () => elsewhere) {
  const mocked = mockApi({
    ...base,
    "/api/heinzel/sessions": { sessions: [{ session_id: helmi, name: "Helmi", state: "awake" }] },
    "/api/heinzel/neighbours": () => ({ heinzels: [one()] }),
    "/api/heinzel/kept-messages": { messages: [] },
    [`${at}/system/runner/chat/heinzel-actions`]: [],
    [`${at}/heinzel/data-rights`]: { session_id: nele, ai: null, allowed: [], hours: [], missed: [], questions: [] },
    [`${at}/heinzel/web-searches`]: { session_id: nele, questions: [], turns: [] },
    [`${at}/heinzel/jobs`]: { session_id: nele, jobs: [], asks: [], limit: {}, zone: "Europe/Berlin", readable: [] },
    ...answers,
  });
  renderAt(`/doctor?chat=${nele}`);
  return mocked;
}
const panel = async () => within(await screen.findByRole("complementary", { name: "Chat" }));

afterEach(() => {
  forgetInside();
  livesHere([]);
  heardOf([]);
  sessionStorage.clear();
  localStorage.clear();
});

describe("where a request goes", () => {
  it("goes over only when it names a Heinzel that lives elsewhere, and a press on a card follows its card", async () => {
    const { calls } = mockApi({ [`${at}/system/runner/chat/heinzel-actions`]: [{ id: "chat-9", actions: [] }] });
    const press = () =>
      api.POST("/system/runner/chat/confirm", { params: { query: { session: "chat-9", action: "a", seen: "s" } } });
    await api.GET("/heinzel/session", { params: { query: { session_id: nele } } });
    heardOf([elsewhere, { ...elsewhere, id: helmi, chats: false }]);
    await api.GET("/heinzel/session", { params: { query: { session_id: nele } } });
    await api.GET("/heinzel/session", { params: { query: { session_id: helmi } } });
    await api.POST("/heinzel/stop-chat-turn", { body: { session_id: nele, request_id: "one" } });
    await press();
    await api.GET("/system/runner/chat/heinzel-actions", { params: { query: { durable_session: nele } } });
    await press();
    expect(calls.map(path)).toEqual([
      "/api/heinzel/session",
      `${at}/heinzel/session`,
      "/api/heinzel/session",
      `${at}/heinzel/stop-chat-turn`,
      "/api/system/runner/chat/confirm",
      `${at}/system/runner/chat/heinzel-actions`,
      `${at}/system/runner/chat/confirm`,
    ]);
    expect(await calls[3]?.json()).toEqual({ session_id: nele, request_id: "one" });
  });

  it("keeps what is written to a Heinzel of this computer here, whoever else names it", async () => {
    const { calls } = mockApi({
      "/api/heinzel/sessions": { sessions: [{ session_id: helmi, name: "Helmi", state: "awake" }] },
      "/api/system/runner/chat/heinzel-actions": [{ id: "chat-1", actions: [] }],
      [`${at}/system/runner/chat/heinzel-actions`]: [{ id: "chat-1", actions: [] }],
    });
    const says = () =>
      api.POST("/heinzel/chat", {
        body: { session_id: helmi, request_id: "one", message: "Hello", when_busy: "follow_up" },
      });
    heardOf([elsewhere, { ...elsewhere, id: helmi }]); // before the page has read who lives here
    await api.GET("/heinzel/sessions");
    expect(livesThere(helmi)).toBeUndefined();
    heardOf([elsewhere, { ...elsewhere, id: helmi }]);
    expect(livesThere(helmi)).toBeUndefined();
    expect(livesThere(nele)).toBeDefined();
    await says();
    for (const id of [helmi, nele])
      await api.GET("/system/runner/chat/heinzel-actions", { params: { query: { durable_session: id } } });
    await api.POST("/system/runner/chat/confirm", {
      params: { query: { session: "chat-1", action: "a", seen: "s" } },
    });
    expect(calls.map(path)).toEqual([
      "/api/heinzel/sessions",
      "/api/heinzel/chat",
      "/api/system/runner/chat/heinzel-actions",
      `${at}/system/runner/chat/heinzel-actions`,
      "/api/system/runner/chat/confirm",
    ]);
  });

  it("writes to one that moved to another computer there, though it still stands here as retired", async () => {
    const list = { sessions: [{ session_id: nele, name: "Nele", state: "retired" }] };
    mockApi({ "/api/heinzel/sessions": list });
    heardOf([elsewhere]);
    await api.GET("/heinzel/sessions");
    expect(livesThere(nele)).toBeDefined();
  });

  it("never asks here for one whose chats were closed, and forgets one that is gone", () => {
    heardOf([elsewhere]);
    heardOf([{ ...elsewhere, chats: false }]);
    expect(livesThere(nele)).toEqual({ connection, workspace: "birch" });
    heardOf([]);
    expect(livesThere(nele)).toBeUndefined();
  });
});

describe("a chat with a Heinzel on another computer", () => {
  it("opens in the same panel, says where it is, and answers from there", async () => {
    const user = userEvent.setup();
    const record: object[] = [said("m1", 1, "user", "Hello"), said("m2", 2, "assistant", "Good morning")];
    const { calls } = open({
      [`${at}/heinzel/session`]: () => talk(...record),
      [`${at}/heinzel/chat`]: async (request: Request) => {
        const { request_id, message } = await request.json();
        record.push(said(request_id, 3, "user", message));
        return { session_id: nele, request_id, disposition: "queued", inbox_position: 3 };
      },
      [`${at}/stream/heinzel/answer-chat`]: async (request: Request) => {
        const { request_id } = await request.json();
        const message = said("m4", 4, "assistant", "It is dry");
        record.push(message);
        return eventStream([["text", { text: "It is" }]], { session_id: nele, request_id, message });
      },
    });
    const chat = await panel();
    expect(await chat.findByText("Good morning")).toBeInTheDocument();
    expect(await chat.findByRole("button", { name: "Nele, On birch. Switch Heinzel" })).toBeInTheDocument();
    // Nothing of this computer goes along, and what is set at its home is not offered here.
    expect(chat.queryByRole("button", { name: "Add something" })).not.toBeInTheDocument();
    expect(chat.queryByRole("button", { name: "Look inside" })).not.toBeInTheDocument();
    await user.type(chat.getByLabelText("Message Nele"), "And the washing?{Enter}");
    expect(await chat.findByText("It is dry")).toBeInTheDocument();
    expect(calls.map(path)).not.toContain("/api/heinzel/chat");
    const kept = /(chat-context|chat-model|todo|commands|messages|own-schedule)$/;
    expect(calls.map(path).filter((each) => each.startsWith(at) && kept.test(each))).toEqual([]);
    await expectAccessible(document.body);
  });

  it("puts no command of another computer into the terminal here", async () => {
    const command = "```sh\nrm -rf notes\n```";
    open({
      [`${at}/heinzel/session`]: () => talk(said("m1", 1, "user", "Hello"), said("m2", 2, "assistant", command)),
    });
    const chat = await panel();
    expect(await chat.findByText("rm -rf notes")).toBeInTheDocument();
    expect(chat.getByRole("button", { name: "Copy the code" })).toBeInTheDocument();
    expect(chat.queryByRole("button", { name: /terminal/i })).not.toBeInTheDocument();
  });

  it("offers no look inside, no change and no going back: that is done where it lives", async () => {
    const user = userEvent.setup();
    setInside(true); // open beside the chat before: it waits for a Heinzel that lives here
    open({
      [`${at}/heinzel/session`]: () => ({
        ...talk(said("m1", 1, "user", "Hello"), { ...said("m2", 2, "assistant", "Good morning"), turn_id: "t1" }),
        rewound: { rewind_id: "r1", at: "2026-12-28T10:00:00Z" },
      }),
    });
    const chat = await panel();
    expect(await chat.findByText("Good morning")).toBeInTheDocument();
    await chat.findByRole("button", { name: "Nele, On birch. Switch Heinzel" });
    expect(document.querySelector("[data-face-press]")).toBeNull();
    expect(document.querySelector("[data-inside-view]")).toBeNull();
    expect(document.querySelector("[data-rewound]")).toBeNull();
    expect(chat.queryByRole("button", { name: "Rewind to before this message" })).not.toBeInTheDocument();
    // Its days and its search are asked for where it lives, too.
    await user.click(chat.getByRole("button", { name: "Nele, On birch. Switch Heinzel" }));
    expect(await screen.findByRole("button", { name: "New Heinzel" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Search this chat" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Delete Nele/ })).not.toBeInTheDocument();
    await user.keyboard("{Escape}");
    await user.click(chat.getByText("About this answer"));
    expect(chat.getByText("Answered by")).toBeInTheDocument();
    expect(chat.queryByRole("button", { name: "Look at it" })).not.toBeInTheDocument();
  });

  it("says of a retired one where it is brought back, and offers neither that nor its deletion", async () => {
    open({ [`${at}/heinzel/session`]: { ...talk(said("m1", 1, "user", "Hello")), state: "retired" } });
    const chat = await panel();
    expect(await chat.findByText("Nele is retired. To bring Nele back, press on birch.")).toBeInTheDocument();
    expect(chat.queryByRole("button", { name: /^(Bring|Restore|Delete)/ })).not.toBeInTheDocument();
    expect(chat.queryByLabelText("Message Nele")).not.toBeInTheDocument();
  });

  it.each([
    { wrote: "nothing", notes: [], says: "Nothing" },
    { wrote: "a note", notes: [{ note: "n-1", title: "Washing", did: "new" }], says: "Washing · written" },
  ])("asks where the Heinzel lives what an answer changed that wrote $wrote", async ({ notes, says }) => {
    const user = userEvent.setup();
    const answer = { ...said("m2", 2, "assistant", "Good morning"), turn_id: turn };
    const { calls } = open({
      [`${at}/heinzel/session`]: talk(said("m1", 1, "user", "Hello"), answer),
      [`${at}/heinzel/changes`]: { session_id: nele, changes: [], more: false, elsewhere: [], offered: [] },
      [`${at}/heinzel/artifacts`]: { artifacts: [] },
      [`${at}/heinzel/answer-done`]: { session_id: nele, turn_id: turn, did: [], notes },
    });
    const chat = await panel();
    await user.click(await chat.findByText("About this answer"));
    const changed = chat.getByText("What it changed").nextElementSibling;
    await waitFor(() => expect(changed).toHaveTextContent(says));
    // `test_of_all_that_hz_can_do_only_the_chat_is_reached` holds that this goes over, with nothing beside these two.
    const [asked] = calls.filter((call) => path(call).endsWith("/heinzel/answer-done"));
    expect(asked?.url.endsWith(`${at}/heinzel/answer-done?session_id=${nele}&turn_id=${turn}`)).toBe(true);
    expect(chat.queryByRole("button", { name: "Washing" })).not.toBeInTheDocument(); // its page is not here
  });

  it.each([
    { places: ["chat"], says: "“Put it on your devices” is on birch." },
    { places: ["chat", "device"], says: "“Take it off your devices” is on birch." },
  ])("says where the press for a widget on the devices is: $says", async ({ places, says }) => {
    const widget = {
      artifact: {
        ...{ artifact_id: "art-00000001", kind: "widget", title: "Merged today", places, size: "medium", every: null },
        ...{ order: 0, made_at: "2026-12-28T10:00:00Z" },
        shows: { kind: "page", html: "", script: "", data: [], rules: [] },
        native: { faces: {}, memory: {}, paint: [], german: false, typed: [] },
      },
      ...{ session_id: nele, name: "Nele", version: 1, saved_at: "2026-12-28T10:00:00Z" },
      ...{ shown_in: turn, turns: [turn], goes_on: "", asks: [], makes_itself: false, after_reading: false },
      look: { age: "grown", build: "regular", accessories: [] },
    };
    const answer = { ...said("m2", 2, "assistant", "Press the button below"), turn_id: turn, changed: true };
    const { calls } = open({
      [`${at}/heinzel/session`]: talk(said("m1", 1, "user", "A widget for my phone"), answer),
      [`${at}/heinzel/changes`]: { session_id: nele, changes: [], more: false, elsewhere: [], offered: [] },
      [`${at}/heinzel/artifacts`]: { artifacts: [widget] },
    });
    const chat = await panel();
    expect(await chat.findByRole("heading", { name: "Merged today" })).toBeInTheDocument();
    expect(await chat.findByText(says)).toBeInTheDocument();
    expect(calls.map(path).filter((each) => /device/.test(each))).toEqual([]);
  });

  it("keeps what is written while the other computer is away, and lets it be taken back", async () => {
    const user = userEvent.setup();
    let kept: object[] = [];
    const { calls } = open(
      {
        [`${at}/heinzel/session`]: gone,
        [`${at}/heinzel/chat`]: async (request: Request) => {
          const { request_id, message } = await request.json();
          kept = [{ request_id, text: message, at: "2026-12-28T10:00:00Z", why: "" }];
          return { status: 424, body: { error: "It goes to birch when it is back", code: "kept" } };
        },
        "/api/heinzel/kept-messages": () => ({ messages: kept }),
        "/api/heinzel/kept-message-drop": () => {
          kept = [];
          return {};
        },
      },
      () => ({ ...elsewhere, there: false }),
    );
    const chat = await panel();
    expect(await chat.findByText(/birch is not there now\. What you write to Nele waits here/)).toBeInTheDocument();
    await user.type(chat.getByLabelText("Message Nele"), "Water the garden{Enter}");
    const away = within(await chat.findByRole("region", { name: "On birch" }));
    expect(await away.findByText("Water the garden")).toBeInTheDocument();
    expect(away.getByText("Goes to birch when it is back")).toBeInTheDocument();
    expect(chat.queryByRole("alert")).not.toBeInTheDocument();
    expect(chat.getByLabelText("Message Nele")).toHaveValue("");
    await user.click(away.getByRole("button", { name: "Take this message back" }));
    await waitFor(() => expect(away.queryByText("Water the garden")).not.toBeInTheDocument());
    expect(calls.map(path)).toContain("/api/heinzel/kept-message-drop");
  });

  it("goes on by the record of the other computer when the way there breaks off in an answer", async () => {
    const user = userEvent.setup();
    let record: object[] = [];
    let reads = 0;
    open({
      [`${at}/heinzel/session`]: () => {
        reads += 1;
        return talk(...record);
      },
      [`${at}/heinzel/chat`]: async (request: Request) => {
        const { request_id } = await request.json();
        return { session_id: nele, request_id, disposition: "queued", inbox_position: 1 };
      },
      [`${at}/stream/heinzel/answer-chat`]: async (request: Request) => {
        const { request_id } = await request.json();
        record = [said(request_id, 1, "user", "Tell me"), said("m2", 2, "assistant", "It went on without you")];
        return new Response('event: text\ndata: {"text": "It went"}\n\n', {
          headers: { "Content-Type": "text/event-stream" },
        });
      },
    });
    const chat = await panel();
    const field = await chat.findByLabelText("Message Nele");
    await waitFor(() => expect(field).toBeEnabled());
    await user.type(field, "Tell me{Enter}");
    expect(await chat.findByText("It went on without you")).toBeInTheDocument();
    expect(reads).toBeGreaterThan(1);
    expect(chat.getAllByText("Tell me")).toHaveLength(1);
    expect(chat.queryByRole("alert")).not.toBeInTheDocument();
    expect(field).toBeEnabled();
  });

  it("takes the conversation off the screen when chats are switched off", async () => {
    let open_ = true;
    const closed = { status: 400, body: { error: "birch says: Chats are not open from there", code: "chats-closed" } };
    open(
      { [`${at}/heinzel/session`]: () => (open_ ? talk(said("m1", 1, "assistant", "Private words")) : closed) },
      () => ({
        ...elsewhere,
        chats: open_,
      }),
    );
    const chat = await panel();
    expect(await chat.findByText("Private words")).toBeInTheDocument();
    open_ = false;
    expect(await chat.findByText("The chats of birch don’t open here now.", {}, { timeout: 8000 })).toBeInTheDocument();
    expect(chat.queryByText("Private words")).not.toBeInTheDocument();
  }, 15_000);

  it("offers only what holds for this once where the Heinzel asks to read something", async () => {
    const user = userEvent.setup();
    const question = `data-${"a".repeat(32)}`;
    const { calls } = open({
      [`${at}/heinzel/session`]: talk(
        said("m1", 1, "user", "My day?"),
        said("m2", 2, "assistant", "I would like to look"),
      ),
      [`${at}/heinzel/data-rights`]: {
        ...{
          session_id: nele,
          ai: null,
          allowed: [],
          hours: [],
          missed: [],
          questions: [{ id: question, kind: "mail" }],
        },
      },
      [`${at}/heinzel/answer-data-question`]: { request_id: null, message: null },
    });
    const chat = await panel();
    await user.click(await chat.findByRole("button", { name: "This time" }));
    expect(chat.queryByRole("button", { name: "Always" })).not.toBeInTheDocument();
    const press = calls.find((call) => path(call) === `${at}/heinzel/answer-data-question`);
    expect(await press?.json()).toMatchObject({ question, answer: "once" });
  });

  it("offers only a no to what would stay and to a command, and says where the yes is pressed", async () => {
    const user = userEvent.setup();
    const standing = heinzelJobs({ session_id: nele, asks: [ask(), suggest(kuno, { ask_id: "ask-kuno-0001" })] });
    const card = (id: string, module: string, does: string) => ({
      ...{ id, tool: "t", module, operation: "o", status: "pending", command: "hz", does, more: "" },
      ...{ values: [{ name: "What", value: id, own: false }], arguments: {}, shown: "s" },
    });
    const { calls } = open({
      [`${at}/heinzel/session`]: talk(said("m1", 1, "assistant", "I would like to")),
      [`${at}/heinzel/jobs`]: standing,
      [`${at}/heinzel/answer-ask`]: standing,
      [`${at}/system/runner/chat/heinzel-actions`]: [
        {
          ...{ id: "chat-9", personal_session_id: nele, context: { kind: "heinzel", ref: nele }, messages: [] },
          actions: [
            card("a1", "heinzel", "run a command on this Mac in the background"),
            card("a2", "tracker", "file a work item"),
          ],
        },
      ],
    });
    const chat = await panel();
    const command = within(await chat.findByRole("region", { name: /wants to run a command/ }));
    const once = within(await chat.findByRole("region", { name: /wants to file a work item/ }));
    const access = within(await chat.findByRole("region", { name: "Nele asks for more access" }));
    const other = within(await chat.findByRole("region", { name: "Kuno" }));
    for (const one of [command, access, other]) {
      expect(one.getByText("A yes to this is pressed on birch. Here you can only say no.")).toBeInTheDocument();
      expect(one.getAllByRole("button").map((button) => button.textContent)).toEqual(["Not now"]);
    }
    expect(once.queryByText(/A yes to this is pressed on birch/)).not.toBeInTheDocument();
    expect(once.getAllByRole("button")).toHaveLength(2);
    await user.click(access.getByRole("button", { name: "Not now" }));
    await waitFor(() => expect(calls.map(path)).toContain(`${at}/heinzel/answer-ask`));
    const press = calls.find((call) => path(call) === `${at}/heinzel/answer-ask`);
    expect(await press?.json()).toMatchObject({ yes: false });
  });
});

it("offers no second try from here for a card of hz itself that nobody knows the end of", async () => {
  const card = (id: string, module: string, does: string) => ({
    ...{ id, tool: "t", module, operation: "o", status: "uncertain", command: "hz", does, more: "" },
    ...{ result: "Nobody knows whether it was done.", values: [], arguments: {}, shown: "s" },
  });
  open({
    [`${at}/heinzel/session`]: talk(said("m1", 1, "assistant", "I would like to")),
    [`${at}/system/runner/chat/heinzel-actions`]: [
      {
        ...{ id: "chat-9", personal_session_id: nele, context: { kind: "heinzel", ref: nele }, messages: [] },
        actions: [card("a1", "heinzel", "run a command"), card("a2", "tracker", "file a work item")],
      },
    ],
  });
  const chat = await panel();
  const again = "To do it again, press on birch.";
  const regionOf = async (does: string) => (await chat.findByText(does)).closest("section") as HTMLElement;
  const [command, once] = [within(await regionOf("run a command")), within(await regionOf("file a work item"))];
  expect(command.getByText(again)).toBeInTheDocument();
  expect(command.queryByRole("button", { name: "Do it again anyway" })).not.toBeInTheDocument();
  expect(command.getByRole("button", { name: "Leave it" })).toBeInTheDocument();
  expect(once.queryByText(again)).not.toBeInTheDocument();
  expect(once.getByRole("button", { name: "Do it again anyway" })).toBeInTheDocument();
});

it("opens from the list by a press, and stays a way to the other workspace until its person let chats in", async () => {
  const user = userEvent.setup();
  let chats = false;
  mockApi({
    ...base,
    "/api/heinzel/sessions": { sessions: [{ session_id: helmi, name: "Helmi", state: "awake" }] },
    "/api/heinzel/session": { ...talk(), session_id: helmi, heinzel_id: helmi, name: "Helmi" },
    "/api/heinzel/neighbours": () => ({ heinzels: [{ ...elsewhere, chats }] }),
    "/api/heinzel/kept-messages": { messages: [] },
    [`${at}/heinzel/session`]: talk(said("m1", 1, "assistant", "I am on birch")),
  });
  const first = renderAt("/doctor");
  const chat = await panel();
  await user.click(await chat.findByRole("button", { name: /^Helmi.*Switch Heinzel$/ }));
  expect(await screen.findByRole("link", { name: /^Nele/ })).toHaveAttribute(
    "href",
    `https://birch.example.test/heinzel/${nele}`,
  );
  first.unmount();
  chats = true;
  renderAt("/doctor");
  const again = await panel();
  await user.click(await again.findByRole("button", { name: /^Helmi.*Switch Heinzel$/ }));
  await user.click(await screen.findByRole("link", { name: /^Nele/ }));
  expect(await again.findByText("I am on birch")).toBeInTheDocument();
});
