// The microphone beside Send (ADR 0230), with a stand-in for the browser's microphone.
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { reloadHeld } from "@/features/runtime/updates/work";
import { expectAccessible } from "@/test/render";
import { ChatField } from "../add/ChatField";
import { JUST_MOVED_MS, NARROW } from "../add/stepAside";
import { useThings } from "../add/things";
import * as recorder from "./record";
import * as server from "./server";

const both: server.Hearing = { ready: true, most_seconds: 120, languages: ["de", "en"], missing: [] };
const english: server.Hearing = { ...both, languages: ["en"], missing: ["de"] };
const get = vi.spyOn(server, "getLanguage");
const stopGetting = vi.spyOn(server, "stopGetting");
const reads = vi.spyOn(navigator, "languages", "get");
const discard = vi.fn();
const finish = vi.fn();
const hear = vi.spyOn(server, "hear");
const record = vi.spyOn(recorder, "record");
const canRecord = vi.spyOn(recorder, "canRecord");
const hearing = vi.spyOn(server, "hearing");
const width = vi.spyOn(HTMLElement.prototype, "offsetWidth", "get");
const sent = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  finish.mockResolvedValue(new Blob(["sound"]));
  canRecord.mockReturnValue(true);
  width.mockReturnValue(NARROW);
  hearing.mockResolvedValue(both);
  localStorage.clear();
  record.mockResolvedValue({ level: () => 0.5, finish, discard });
  vi.spyOn(recorder, "forHz").mockResolvedValue("A".repeat(50_000));
  hear.mockResolvedValue({ text: "um fünf Uhr" });
  reads.mockReturnValue(["en-GB"]);
  window.matchMedia ??= vi.fn().mockReturnValue({ matches: false }) as never;
});

function Field({ first = "", chat = "hz-voice" }: { first?: string; chat?: string }) {
  const things = useThings(chat);
  const input = useRef<HTMLTextAreaElement>(null);
  const [text, setText] = useState(first);
  return (
    <ChatField
      sessionId={chat}
      name="Helmi"
      things={things}
      signs={[]}
      onSigns={() => {}}
      input={input}
      id="field"
      label="Message"
      value={text}
      maxLength={1000}
      placeholder="Message Helmi"
      disabled={false}
      onValue={setText}
      onKeyDown={() => {}}
      send={{ label: "Send", disabled: !text }}
    />
  );
}
const show = (props = {}) =>
  render(
    <Providers client={queryClient()}>
      <MemoryRouter>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            sent();
          }}
        >
          <Field {...props} />
        </form>
      </MemoryRouter>
    </Providers>,
  );
const field = () => screen.getByLabelText<HTMLTextAreaElement>("Message");
const speak = async () => {
  await userEvent.click(await screen.findByRole("button", { name: "Speak" }));
  return screen.findByRole("button", { name: "Done speaking" });
};

it("puts what was said at the caret, and what stood there stays", async () => {
  const { container } = show({ first: "Come today, please" });
  field().setSelectionRange(10, 10);
  const done = await speak();
  expect(screen.getByRole("timer")).toHaveTextContent("0:00");
  await expectAccessible(container);
  await userEvent.click(done);
  await waitFor(() => expect(field()).toHaveValue("Come today um fünf Uhr, please"));
  expect(field().selectionStart).toBe(22);
  expect(screen.getByRole("button", { name: "Speak" })).toBeEnabled();
});

it("in a narrow field takes no second tap that was meant for the button before it", async () => {
  const now = vi.spyOn(performance, "now");
  const tap = (name: string) => fireEvent.click(screen.getByRole("button", { name }), { detail: 1 });
  try {
    width.mockReturnValue(NARROW - 1);
    now.mockReturnValue(1000);
    show({ first: "Hello" });
    await screen.findByRole("button", { name: "Speak" });
    // The message has gone: the microphone stands where Send was.
    fireEvent.change(field(), { target: { value: "" } });
    tap("Speak");
    expect(record).not.toHaveBeenCalled();
    now.mockReturnValue(1000 + JUST_MOVED_MS);
    tap("Speak");
    // The words are there: Send stands where the hook was.
    await screen.findByRole("button", { name: "Done speaking" });
    tap("Done speaking");
    await waitFor(() => expect(field()).toHaveValue("um fünf Uhr"));
    tap("Send");
    expect(sent).not.toHaveBeenCalled();
    now.mockReturnValue(1000 + 2 * JUST_MOVED_MS);
    tap("Send");
    expect(sent).toHaveBeenCalledOnce();
  } finally {
    now.mockRestore();
  }
});

it("in a narrow field takes the first press as soon as the microphone is there", async () => {
  width.mockReturnValue(NARROW - 1);
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Speak" }), { detail: 1 });
  expect(await screen.findByRole("button", { name: "Done speaking" })).toBeVisible();
});

it("throws the recording away with Escape, and the chat stays", async () => {
  const above = vi.fn();
  document.addEventListener("keydown", above);
  show({ first: "Hello" });
  await speak();
  fireEvent.keyDown(field(), { key: "Escape" });
  document.removeEventListener("keydown", above);
  expect(discard).toHaveBeenCalled();
  expect(above).not.toHaveBeenCalled();
  expect(hear).not.toHaveBeenCalled();
  expect(field()).toHaveValue("Hello");
  expect(screen.queryByText("Listening", { selector: "span" })).toBeNull();
});

it("says why it didn't work, and sends the same recording once more", async () => {
  hear.mockRejectedValueOnce(new TypeError("Failed to fetch"));
  const { container } = show();
  await userEvent.click(await speak());
  expect(await screen.findByRole("alert")).toHaveTextContent("That didn't work. hz could not be reached.");
  await expectAccessible(container);
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(field()).toHaveValue("um fünf Uhr"));
  expect(record).toHaveBeenCalledOnce();
});

it("says that the microphone is not allowed", async () => {
  record.mockRejectedValueOnce(new DOMException("no", "NotAllowedError"));
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Speak" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("not allowed here");
  await userEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("alert")).toBeNull();
});

it("says that no words were heard", async () => {
  hear.mockResolvedValueOnce({ text: "" });
  show();
  await userEvent.click(await speak());
  expect(await screen.findByRole("alert")).toHaveTextContent("No words were heard");
});

it("stops by itself after two minutes, and counts the last seconds down", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    show();
    await act(() => vi.advanceTimersByTimeAsync(10));
    fireEvent.click(screen.getByRole("button", { name: "Speak" }));
    await act(() => vi.advanceTimersByTimeAsync(115_000));
    expect(screen.getByRole("timer")).toHaveTextContent("5 s left");
    expect(finish).not.toHaveBeenCalled();
    await act(() => vi.advanceTimersByTimeAsync(6_000));
    expect(finish).toHaveBeenCalledOnce();
    expect(field()).toHaveValue("um fünf Uhr");
  } finally {
    vi.useRealTimers();
  }
});

const getting = (part: number, over = false, problem = ""): server.Hearing => ({
  ...(over && !problem ? both : english),
  getting: { language: "de", part, over, problem },
});

it("asks a German reader at the first press whether to get German, and doesn't ask again", async () => {
  reads.mockReturnValue(["de-DE", "en"]);
  hearing.mockResolvedValue(english);
  const { container } = show();
  await userEvent.click(await screen.findByRole("button", { name: "Speak" }));
  expect(screen.getByRole("alert")).toHaveTextContent("German isn't on this Mac yet. Get it from Apple?");
  expect(get).not.toHaveBeenCalled();
  await expectAccessible(container);
  await userEvent.click(screen.getByRole("button", { name: "Speak English" }));
  await userEvent.click(await screen.findByRole("button", { name: "Done speaking" }));
  await waitFor(() => expect(field()).toHaveValue("um fünf Uhr"));
  await speak();
});

it("gets the language, says how far it is, and makes words of what was said before", async () => {
  hearing.mockResolvedValueOnce(english).mockResolvedValueOnce(getting(0.42)).mockResolvedValue(getting(1, true));
  hear.mockResolvedValueOnce({ text: "Yeah, bitter.", perhaps: "de" }).mockResolvedValue({ text: "Ja, bitte." });
  get.mockResolvedValue(getting(0));
  const { container } = show();
  await userEvent.click(await speak());
  expect(await screen.findByRole("alert")).toHaveTextContent("That may have been German");
  expect(field()).toHaveValue("");
  await userEvent.click(screen.getByRole("button", { name: "Get German" }));
  await waitFor(() => expect(screen.getByRole("progressbar")).toHaveValue(42), { timeout: 3000 });
  await expectAccessible(container);
  await waitFor(() => expect(field()).toHaveValue("Ja, bitte."), { timeout: 3000 });
  expect(record).toHaveBeenCalledOnce();
});

it("uses the words anyway", async () => {
  hearing.mockResolvedValue(english);
  hear.mockResolvedValueOnce({ text: "Helmi, tea?", perhaps: "de" });
  show();
  await userEvent.click(await speak());
  await userEvent.click(await screen.findByRole("button", { name: "Use the words anyway" }));
  expect(field()).toHaveValue("Helmi, tea?");
  expect(get).not.toHaveBeenCalled();
});

it.each([
  ["en-GB", ["Get English", "Get German"]],
  ["de-DE", ["Get German", "Get English"]],
  ["fr-FR", ["Get German", "Get English"]],
])("on a Mac with neither language offers both, the reader's own first (%s)", async (reader, offers) => {
  reads.mockReturnValue([reader]);
  hearing.mockResolvedValue({ ...both, languages: [], missing: ["de", "en"] });
  get.mockResolvedValue({ ...both, languages: [], getting: { language: "en", part: 0, over: false, problem: "" } });
  const { container } = show();
  for (const _press of ["first", "after Close"]) {
    await userEvent.click(await screen.findByRole("button", { name: "Speak" }));
    expect(screen.getByRole("alert")).toHaveTextContent("neither German nor English");
    expect(screen.getAllByRole("button", { name: /^Get / }).map((each) => each.textContent)).toEqual(offers);
    await expectAccessible(container);
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
  }
  await userEvent.click(screen.getByRole("button", { name: "Speak" }));
  await userEvent.click(screen.getByRole("button", { name: "Get English" }));
  expect(get).toHaveBeenCalledWith("en");
  expect(screen.getByRole("progressbar", { name: "Getting English from Apple" })).toBeVisible();
  expect(record).not.toHaveBeenCalled();
});

it("after 'Use the words anyway' the next uncertain words go in at once, and German can still be had", async () => {
  hearing.mockResolvedValueOnce(english).mockResolvedValue(getting(1, true));
  hear.mockResolvedValue({ text: "Yeah, bitter.", perhaps: "de" });
  get.mockResolvedValue(getting(0));
  const { container } = show();
  await userEvent.click(await speak());
  await userEvent.click(await screen.findByRole("button", { name: "Use the words anyway" }));
  expect(field()).toHaveValue("Yeah, bitter.");
  await userEvent.click(await speak());
  await waitFor(() => expect(field()).toHaveValue("Yeah, bitter. Yeah, bitter."));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByText("That may have been German.")).toBeVisible();
  expect(reloadHeld()).toBe(false); // nothing is left to lose
  await expectAccessible(container);
  await userEvent.click(screen.getByRole("button", { name: "Get German" }));
  expect(get).toHaveBeenCalledWith("de");
  expect(await screen.findByText(/German is here/, {}, { timeout: 3000 })).toBeVisible();
  expect(field()).toHaveValue("Yeah, bitter. Yeah, bitter.");
  expect(hear).toHaveBeenCalledTimes(2);
});

it("holds the reload after an update as long as a recording is kept", async () => {
  hear.mockRejectedValueOnce(new TypeError("Failed to fetch"));
  const { unmount } = show();
  await userEvent.click(await speak());
  await screen.findByRole("alert");
  expect(reloadHeld()).toBe(true);
  await userEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(reloadHeld()).toBe(false);
  hearing.mockResolvedValue(english);
  hear.mockResolvedValueOnce({ text: "Yeah, bitter.", perhaps: "de" });
  await userEvent.click(await speak());
  await screen.findByRole("button", { name: "Get German" });
  expect(reloadHeld()).toBe(true);
  unmount();
  expect(reloadHeld()).toBe(false);
});

it("tries the same language again after it could not be had, and loses no words over it", async () => {
  hearing.mockResolvedValue(english);
  hear.mockResolvedValueOnce({ text: "Helmi, tea?", perhaps: "de" });
  get.mockRejectedValue(new TypeError("Failed to fetch"));
  show();
  await userEvent.click(await speak());
  await userEvent.click(await screen.findByRole("button", { name: "Get German" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("German could not be fetched");
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("German could not be fetched");
  expect(get.mock.calls).toEqual([["de"], ["de"]]);
  expect(record).toHaveBeenCalledOnce();
  expect(hear).toHaveBeenCalledOnce();
  await userEvent.click(screen.getByRole("button", { name: "Use the words anyway" }));
  expect(field()).toHaveValue("Helmi, tea?");
  expect(reloadHeld()).toBe(false);
});

it("after Stop offers the language again and not a download that is over", async () => {
  hearing.mockResolvedValueOnce(english).mockResolvedValue(getting(0.1));
  hear.mockResolvedValueOnce({ text: "Helmi, tea?", perhaps: "de" });
  get.mockResolvedValue(getting(0));
  stopGetting.mockReturnValue(new Promise(() => {})); // hz has not answered yet
  reads.mockReturnValue(["en-GB"]);
  show();
  await userEvent.click(await speak());
  await userEvent.click(await screen.findByRole("button", { name: "Get German" }));
  await userEvent.click(await screen.findByRole("button", { name: "Stop" }));
  // What was said is still here.
  expect(screen.getByRole("button", { name: "Use the words anyway" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Close" }));
  await speak();
  expect(record).toHaveBeenCalledTimes(2);
});

it("stops getting a language, and says when it could not be had", async () => {
  reads.mockReturnValue(["de"]);
  hearing.mockResolvedValueOnce(english).mockResolvedValue(getting(0.1, true, "failed"));
  get.mockResolvedValue(getting(0));
  stopGetting.mockResolvedValue(getting(0, true, "stopped"));
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Speak" }));
  await userEvent.click(screen.getByRole("button", { name: "Get German" }));
  await userEvent.click(screen.getByRole("button", { name: "Stop" }));
  expect(stopGetting).toHaveBeenCalled();
  expect(screen.queryByRole("progressbar")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Speak" }));
  await userEvent.click(screen.getByRole("button", { name: "Get German" }));
  expect(await screen.findByRole("alert", {}, { timeout: 3000 })).toHaveTextContent("could not be fetched");
});

it("lets go of the microphone when the chat is left", async () => {
  const { unmount } = show();
  await speak();
  unmount();
  expect(discard).toHaveBeenCalled();
});

it.each([
  ["the browser has none", () => canRecord.mockReturnValue(false)],
  ["hz can't do it here", () => hearing.mockResolvedValue({ ...both, ready: false, languages: [] })],
  ["hz is too old", () => hearing.mockRejectedValue(new Error("HTTP 404"))],
])("shows no microphone and says nothing when %s", async (_why, set) => {
  set();
  show();
  await act(() => Promise.resolve());
  expect(screen.queryByRole("button", { name: "Speak" })).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("a get that fails late leaves the recording begun since then alone", async () => {
  reads.mockReturnValue(["de"]);
  hearing.mockResolvedValue(english);
  let fail = (_why: Error) => {};
  get.mockReturnValue(new Promise((_resolve, reject) => (fail = reject)));
  stopGetting.mockResolvedValue(english);
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Speak" }));
  await userEvent.click(screen.getByRole("button", { name: "Get German" }));
  await userEvent.click(screen.getByRole("button", { name: "Stop" }));
  await userEvent.click(screen.getByRole("button", { name: "Speak" }));
  await userEvent.click(screen.getByRole("button", { name: "Speak English" }));
  await screen.findByRole("button", { name: "Done speaking" });
  await act(async () => fail(new TypeError("Failed to fetch")));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByRole("button", { name: "Done speaking" })).toBeVisible();
});

it.each([
  ["is not there", english, "German could not be fetched"],
  ["is there after all", both, "German is here"],
])("stops waiting when hz no longer knows of the download and German %s", async (_how, after, says) => {
  reads.mockReturnValue(["de"]);
  hearing.mockResolvedValueOnce(english).mockResolvedValue(after); // hz started anew: no `getting`
  get.mockResolvedValue(getting(0));
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Speak" }));
  await userEvent.click(screen.getByRole("button", { name: "Get German" }));
  expect(await screen.findByText(new RegExp(says), {}, { timeout: 3000 })).toBeVisible();
  expect(screen.queryByRole("progressbar")).toBeNull();
});

it("stops waiting too when a look on focus is the first to come back from an hz that started anew", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    reads.mockReturnValue(["de"]);
    hearing.mockResolvedValue(english);
    get.mockResolvedValue(getting(0));
    show();
    await act(() => vi.advanceTimersByTimeAsync(10));
    fireEvent.click(screen.getByRole("button", { name: "Speak" }));
    fireEvent.click(screen.getByRole("button", { name: "Get German" }));
    await act(() => vi.advanceTimersByTimeAsync(10));
    fireEvent.focus(window);
    await act(() => vi.advanceTimersByTimeAsync(10)); // the page has drawn that answer before it asks again
    await act(() => vi.advanceTimersByTimeAsync(3_200));
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.getByRole("alert")).toBeVisible();
  } finally {
    vi.useRealTimers();
  }
});

it("goes on waiting while hz has not yet taken up the download", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    reads.mockReturnValue(["de"]);
    hearing.mockResolvedValue(english);
    get.mockReturnValue(new Promise(() => {}));
    show();
    await act(() => vi.advanceTimersByTimeAsync(10));
    fireEvent.click(screen.getByRole("button", { name: "Speak" }));
    fireEvent.click(screen.getByRole("button", { name: "Get German" }));
    await act(() => vi.advanceTimersByTimeAsync(3_000));
    expect(screen.getByRole("progressbar")).toBeVisible();
  } finally {
    vi.useRealTimers();
  }
});

it("keeps the recording when hz could not look at the languages on focus", async () => {
  hear.mockRejectedValueOnce(new TypeError("Failed to fetch"));
  show();
  await userEvent.click(await speak());
  await screen.findByRole("alert");
  hearing.mockResolvedValueOnce({ ...both, ready: false, languages: [], unsure: true });
  await act(async () => fireEvent.focus(window));
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(field()).toHaveValue("um fünf Uhr"));
  expect(record).toHaveBeenCalledOnce();
});

it("keeps the two minutes of a running recording when hz could not look on focus", async () => {
  show();
  await speak();
  hearing.mockResolvedValueOnce({ ...both, ready: false, languages: [], unsure: true });
  await act(async () => fireEvent.focus(window));
  expect(screen.getByRole("button", { name: "Done speaking" })).toBeVisible();
  expect(finish).not.toHaveBeenCalled();
});

const unsure: server.Hearing = { ...both, ready: false, languages: [], unsure: true };

it("goes on getting a language when hz could not look in between", async () => {
  reads.mockReturnValue(["de"]);
  hearing.mockResolvedValueOnce(english).mockResolvedValue(unsure);
  get.mockResolvedValue(getting(0));
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Speak" }));
  await userEvent.click(screen.getByRole("button", { name: "Get German" }));
  await waitFor(() => expect(hearing).toHaveBeenCalledTimes(3), { timeout: 4000 });
  expect(screen.getByRole("progressbar")).toBeVisible();
  hearing.mockResolvedValue(both);
  expect(await screen.findByText(/German is here/, {}, { timeout: 3000 })).toBeVisible();
});

it("keeps the microphone when hz could not look as the download was stopped", async () => {
  reads.mockReturnValue(["de"]);
  hearing.mockResolvedValue(english);
  get.mockResolvedValue(getting(0));
  stopGetting.mockResolvedValue(unsure);
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Speak" }));
  await userEvent.click(screen.getByRole("button", { name: "Get German" }));
  await userEvent.click(screen.getByRole("button", { name: "Stop" }));
  await act(async () => {});
  expect(stopGetting).toHaveBeenCalledOnce();
  expect(screen.getByRole("button", { name: "Speak" })).toBeVisible();
});
