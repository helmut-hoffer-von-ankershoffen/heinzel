// "My profile": what the person wants of every Heinzel, written, saved, taken back, and never lost without a question.
import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { keys } from "@/api/keys";
import { wordsHoldReload } from "@/features/runtime/updates/work";
import { shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const you = { name: "", heinzel: "", turn: "", through: [] };
const FILE = "/home/ada/Heinzel/Notes/larch/My profile.md";
const view = (text = "", more: object = {}) => ({
  text,
  letters: text.length,
  most: 4000,
  over: 0,
  keys: false,
  on: true,
  file: FILE,
  note: text ? "n-profile" : "",
  workspace: "larch",
  version: text ? `v-${text.length}` : "",
  at: text ? "2026-12-27T10:00:00Z" : null,
  by: you,
  undo: text !== "",
  other: "",
  beside: null,
  ...more,
});
const line = (heinzel: string, name: string, words: string, marked = false) => ({
  ...{ heinzel, name, words, line: `- ${words}`, marked },
});

type Shown = {
  now?: object;
  lines?: object[];
  files?: object[];
  save?: (body: { text: string; version: string }) => object | Promise<object>;
};

function shown({ now = view(), lines = [], files = [], save }: Shown = {}) {
  let stands = now;
  const take = (then: object) => {
    if (!("status" in then)) stands = then;
    return then;
  };
  const api = mockApi({
    ...shell,
    "/api/system/config/set": "config.toml",
    "/api/heinzel/person-profile": () => stands,
    "/api/heinzel/person-profile-lines": () => ({ lines }),
    "/api/heinzel/person-profile-found": { files },
    "/api/heinzel/person-profile-save": async (request: Request) => {
      const body = await request.clone().json();
      return take((await save?.(body)) ?? view(body.text));
    },
    "/api/heinzel/person-profile-undo": () => take(view("Before.", { undo: false })),
    "/api/heinzel/person-profile-move": () => {
      lines = [];
      return take(view("Short answers.\n\n- Rides a red bicycle"));
    },
    "/api/heinzel/person-profile-take": {
      ...{ of: "claude-code", file: "/home/ada/.claude/CLAUDE.md", text: "Short answers.", others: ["taste.md"] },
    },
  });
  const sent = async (name: string) => {
    const call = api.calls.findLast((one) => one.url.endsWith(`/heinzel/person-profile-${name}`));
    return call ? call.clone().json() : null;
  };
  return { ...api, sent, show: take, ...renderAt("/profile") };
}
const field = () => screen.findByRole("textbox", { name: "What I want of every Heinzel" });
const button = (name: string | RegExp) => screen.getByRole("button", { name });

afterEach(() => localStorage.clear());

describe("what I want of every Heinzel", () => {
  it("is written, counted, saved and taken back, above the facts that were there before", async () => {
    const user = userEvent.setup();
    const { container, sent } = shown();
    const text = await field();
    expect(screen.getByRole("heading", { name: "Facts about you" })).toBeVisible();
    expect(screen.getByText(/It stays private otherwise/)).toBeVisible();
    expect(button("Save")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Undo the last change" })).toBeNull();
    await expectAccessible(container);
    await user.type(text, "Short answers.");
    expect(screen.getByText("14 of 4,000 letters")).toBeVisible();
    await user.click(button("Save"));
    expect(await screen.findByText(/go by it from their next answer/)).toBeVisible();
    expect(await sent("save")).toEqual({ text: "Short answers.", version: "" });
    await user.click(button("Undo the last change"));
    await waitFor(() => expect(text).toHaveValue("Before."));
    expect(await sent("undo")).toEqual({ version: "v-14" });
    expect(screen.getByText("It is as it was before.")).toBeVisible();
  });

  it("keeps what is typed while a save is on its way, and calls its own save nobody else's change", async () => {
    const user = userEvent.setup();
    let arrive = () => {};
    const way = new Promise<void>((resolve) => {
      arrive = resolve;
    });
    shown({ now: view("Short."), save: ({ text }) => way.then(() => view(text)) });
    const text = await field();
    await user.type(text, " Kind.");
    expect(wordsHoldReload(), "an update that waits says that it waits for them").toBe(true);
    await user.click(button("Save"));
    await user.type(text, " Warm.");
    arrive();
    await waitFor(() => expect(button("Save")).toBeEnabled());
    expect(text).toHaveValue("Short. Kind. Warm.");
    expect(screen.queryByText(/changed meanwhile/)).toBeNull();
  });

  it("begins with three headings to press, which are gone once they are there", async () => {
    const user = userEvent.setup();
    shown();
    const text = await field();
    await user.click(button("How to talk to me"));
    expect(text).toHaveValue("## How to talk to me\n\n");
    expect(text).toHaveFocus();
    expect(screen.queryByRole("button", { name: "How to talk to me" })).toBeNull();
    await user.click(button("Leave out"));
    expect(text).toHaveValue("## How to talk to me\n\n## Leave out\n\n");
  });

  it("does not save more letters than a Heinzel hears, and says how many are too many", async () => {
    const user = userEvent.setup();
    shown({ now: view("Short.") });
    const text = await field();
    await user.click(text);
    await user.paste("x".repeat(4306));
    expect(screen.getByText("312 letters too many")).toBeVisible();
    expect(button("Save")).toBeDisabled();
  });

  it("says what changed meanwhile, and loses neither text", async () => {
    const user = userEvent.setup();
    const { client, show, sent } = shown({ now: view("Short.") });
    await user.type(await field(), " Mine.");
    show(view("Theirs, longer.", { by: { ...you, name: "Helmi", heinzel: "hz-1" } }));
    await act(() => client.invalidateQueries({ queryKey: keys.heinzel.person("text") }));
    expect(await screen.findByText(/It changed meanwhile \(Helmi\)/)).toBeVisible();
    expect(await field()).toHaveValue("Short. Mine.");
    await user.click(button("Keep mine"));
    await user.click(button("Save"));
    await waitFor(async () => expect(await sent("save")).toEqual({ text: "Short. Mine.", version: "v-15" }));
  });

  it("asks before another page takes words away that are not saved", async () => {
    const user = userEvent.setup();
    const { router } = shown({ now: view("Short.") });
    await user.type(await field(), " Mine.");
    await act(async () => router.navigate("/doctor"));
    await user.click(await screen.findByRole("button", { name: "Keep writing" }));
    expect(await field()).toHaveValue("Short. Mine.");
    await act(async () => router.navigate("/doctor"));
    await user.click(await screen.findByRole("button", { name: "Leave" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/doctor"));
  });

  it("has one plain line for a key, a text that is too long, and one of another computer", async () => {
    shown({ now: view("Long.", { keys: true, over: 5, other: "n-other" }) });
    await field();
    expect(screen.getByText(/looks like a password or a key/)).toBeVisible();
    expect(screen.getByText(/hear only its beginning/)).toBeVisible();
    expect(button("Look at it")).toBeVisible();
  });

  it("takes a note of that name only over the text the person has seen", async () => {
    const user = userEvent.setup();
    const { sent } = shown({ now: view("", { beside: { note: "n-1", text: "Be kind.", version: "v-note" } }) });
    await field();
    await user.click(button("Put it into the field"));
    expect(await field()).toHaveValue("Be kind.");
    await user.click(button("Save"));
    await waitFor(async () => expect(await sent("save")).toEqual({ text: "Be kind.", version: "v-note" }));
  });

  it("shows the way to that note also to who has typed already, and keeps what they typed", async () => {
    const user = userEvent.setup();
    const { sent } = shown({
      now: view("", { beside: { note: "n-1", text: "Be kind.", version: "v-note" } }),
      save: ({ text, version }) =>
        version === "v-note" ? view(text) : { status: 400, body: { detail: "Look at it" } },
    });
    await user.type(await field(), "Short answers.");
    await user.click(button("Save"));
    expect(await screen.findByText(/That did not work/)).toBeVisible();
    await user.click(button("Put it into the field"));
    expect(await field()).toHaveValue("Be kind.\n\nShort answers.");
    expect(screen.queryByText(/That did not work/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Put it into the field" })).toBeNull();
    await user.click(button("Save"));
    await waitFor(async () =>
      expect(await sent("save")).toEqual({ text: "Be kind.\n\nShort answers.", version: "v-note" }),
    );
  });

  it("puts the file of another program into the field, and saves nothing by itself", async () => {
    const user = userEvent.setup();
    const { sent } = shown({ files: [{ of: "claude-code", file: "/home/ada/.claude/CLAUDE.md" }] });
    await user.click(await screen.findByRole("button", { name: /^Put that into the field/ }));
    await waitFor(async () => expect(await field()).toHaveValue("Short answers."));
    expect(screen.getByText(/It names other files, which are not in here: taste.md/)).toBeVisible();
    expect(await sent("take")).toEqual({ of: "claude-code" });
    expect(await sent("save")).toBeNull();
  });

  it("does not say that Heinzels go by it while it is switched off", async () => {
    const user = userEvent.setup();
    shown({ now: view("Short.", { on: false }), save: ({ text }) => view(text, { on: false }) });
    await user.type(await field(), " Kind.");
    await user.click(button("Save"));
    expect(await screen.findByText(/^Saved\. No Heinzel goes by it while/)).toBeVisible();
    expect(screen.queryByText(/go by it from their next answer/)).toBeNull();
  });

  it("is switched off and on with one press", async () => {
    const user = userEvent.setup();
    const { calls } = shown({ now: view("Short.") });
    await field();
    await user.click(screen.getByRole("switch", { name: "Heinzels go by my profile" }));
    expect(await screen.findByText(/No Heinzel hears it now/)).toBeVisible();
    const set = new URL(calls.find((call) => call.url.includes("/config/set"))?.url ?? "");
    expect(set.searchParams.get("key")).toBe("hz.heinzel_profile");
    expect(set.searchParams.get("value")).toBe("false");
  });
});

describe("what single Heinzels noted about me", () => {
  const two = [line("hz-1", "Helmi", "Rides a red bicycle"), line("hz-2", "Bo", "Likes tulips", true)];

  it("moves only what is ticked, and nothing is ticked beforehand", async () => {
    const user = userEvent.setup();
    const { container, sent } = shown({ now: view("Short answers."), lines: two });
    expect(await screen.findByText("2 Heinzels noted 2 things about you.")).toBeVisible();
    await user.click(button("Look at them"));
    const boxes = screen.getAllByRole("checkbox");
    expect(boxes.map((box) => (box as HTMLInputElement).checked)).toEqual([false, false]);
    expect(button("Move to my profile")).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: /Likes tulips.*Bo.*somebody else's words/ })).toBeVisible();
    await expectAccessible(container);
    await user.click(boxes[0] as HTMLElement);
    await user.click(button("Move to my profile"));
    await waitFor(async () => expect(await field()).toHaveValue("Short answers.\n\n- Rides a red bicycle"));
    expect(await sent("move")).toEqual({
      lines: [{ heinzel: "hz-1", line: "- Rides a red bicycle" }],
      version: "v-14",
    });
  });

  it("stays away after Not now until there is something new", async () => {
    const user = userEvent.setup();
    const first = shown({ lines: two });
    await user.click(await screen.findByRole("button", { name: "Look at them" }));
    await user.click(button("Not now"));
    expect(screen.queryByText(/noted 2 things/)).toBeNull();
    expect(localStorage.getItem("hz.profile.noted")).not.toContain("bicycle");
    first.unmount();
    const again = shown({ lines: two });
    await field();
    expect(screen.queryByText(/noted 2 things/)).toBeNull();
    again.unmount();
    shown({ lines: [...two, line("hz-1", "Helmi", "Sings")] });
    expect(await screen.findByText("2 Heinzels noted 3 things about you.")).toBeVisible();
  });
});

it("is found in the search by the words people have for it", async () => {
  const user = userEvent.setup();
  shown({ now: view("Short.") });
  await field();
  await user.keyboard("{Meta>}k{/Meta}");
  const search = await screen.findByRole("combobox");
  for (const word of ["taste", "Vorlieben", "Geschmack", "tone"]) {
    await user.clear(search);
    await user.type(search, word);
    expect(screen.getByRole("option", { name: /My profile/ })).toBeVisible();
  }
});
