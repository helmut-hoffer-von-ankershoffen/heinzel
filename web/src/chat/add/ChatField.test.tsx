// The field of a chat: a plus with its menu, a paste and a drop, what stands above the words, and one round button. A
// real browser measures it and opens the system's pickers (web/e2e/chat-add.mjs).
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { expectAccessible, mockApi } from "@/test/render";
import { ChatField } from "./ChatField";
import * as device from "./device";
import { SentThings } from "./SentThings";
import * as server from "./server";
import { forgetThings, setTiles, tileOf, useThings } from "./things";
import type { Thing } from "./types";

// A chat of its own for each test: what it takes is asked for once.
let chat = "";
let count = 0;
const plain = { says: "", preview: "", sent: false, here: true, change: false };
const bed: Thing = {
  ...plain,
  id: "one",
  kind: "picture",
  name: "Garden bed.jpg",
  bytes: 482_000,
  width: 4,
  height: 3,
};
const lease: Thing = { ...plain, id: "two", kind: "pdf", name: "Lease.pdf", bytes: 2_400_000, pages: 6 };
const adding = {
  ...{ pictures: true, pictures_why: "", folders: true, folders_why: "", most_bytes: 20_000_000, most_files: 10 },
  ...{ accept: ["text/plain"], endings: [".txt"], goes_to: "Claude", machine: "Mac mini" },
};

const place = {
  ...{ about: "", letter: "P", picture: null, tools: 7, why: "", account: "", since: null },
  ...{
    signing_in: null,
    by_itself: "no",
    yes_as: null,
    last_used: null,
    last_fault: null,
    off_here: false,
    source: "known",
  },
};
const list = {
  "/api/heinzel/tool-places": {
    places: [
      { ...place, place: "known:pubmed", name: "PubMed", state: "ready" },
      { ...place, place: "known:alphaxiv", name: "alphaXiv", state: "signed-in" },
      { ...place, place: "known:strava", name: "Strava", state: "sign-in" },
      { ...place, place: "known:github", name: "GitHub", state: "not-possible", why: "It lets in only apps it knows." },
    ],
    ...{ hidden: [], machine: "Mac mini", here: false },
  },
};

function Field({ onSend = () => {}, onStop }: { onSend?: (things: Thing[]) => void; onStop?: () => void }) {
  const things = useThings(chat);
  const input = useRef<HTMLTextAreaElement>(null);
  const [text, setText] = useState("");
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        onSend(things.take());
      }}
    >
      <div data-chat="">
        <ChatField
          {...{ sessionId: chat, name: "Pip", things, input, id: "field", label: "Message Pip", value: text }}
          {...{ maxLength: 4000, placeholder: "Message Pip", disabled: false, onValue: setText, onKeyDown: () => {} }}
          signs={[]}
          onSigns={() => {}}
          send={{ label: "Send", disabled: !things.ready || (!text && !things.any) }}
          stop={onStop}
        />
      </div>
    </form>
  );
}
const shown = (field = <Field />) =>
  render(
    <Providers client={queryClient()}>
      <MemoryRouter>{field}</MemoryRouter>
    </Providers>,
  );

beforeEach(() => {
  count += 1;
  chat = `hz-${count}`;
  forgetThings();
  sessionStorage.clear();
  localStorage.clear();
});

afterEach(() => {
  vi.restoreAllMocks();
});

it("asks hz for nothing until the plus is pressed, then opens a menu the keyboard alone can use", async () => {
  const { calls } = mockApi({ "/api/heinzel/adding": adding, ...list });
  const { container } = shown();
  expect(calls).toHaveLength(0);
  const plus = screen.getByRole("button", { name: "Add files, photos or connectors" });
  plus.focus();
  await userEvent.keyboard("{Enter}");
  const menu = await screen.findByRole("menu", { name: "Add to your message" });
  // This machine has no camera, so that line is not there.
  expect(
    within(menu)
      .getAllByRole("menuitem")
      .map((item) => item.textContent),
  ).toEqual(["Add files or photosCtrl U", "Add a folder", "Connectors2 on"]);
  expect(within(menu).getByRole("menuitem", { name: /files or photos/ })).toHaveFocus();
  await expectAccessible(container);
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  expect(plus).toHaveFocus();
});

it.each(["comes late", "fails"])(
  "offers no file, folder or photo while hz has not said yes: its answer %s",
  async (how) => {
    let answer = (_: typeof adding) => {};
    const promise = new Promise<typeof adding>((resolve) => {
      answer = resolve;
    });
    mockApi(list);
    vi.spyOn(server, "adding").mockImplementation(() =>
      how === "fails" ? Promise.reject(new Error("no answer")) : promise,
    );
    vi.spyOn(device, "hasCamera").mockResolvedValue(true);
    shown();
    await userEvent.click(screen.getByRole("button", { name: "Add files, photos or connectors" }));
    const lines = () => screen.getAllByRole("menuitem").map((item) => item.textContent);
    await screen.findByRole("menuitem", { name: /Connectors/ });
    expect(lines()).toEqual(["Connectors2 on"]);
    if (how === "fails") return;
    await act(async () => answer(adding));
    expect(lines()).toEqual(["Add files or photosCtrl U", "Add a folder", "Take a photo", "Connectors2 on"]);
  },
);

it.each([true, false])("opens the system's files by the keys only when hz says yes: %s", async (yes) => {
  mockApi({
    "/api/heinzel/adding": { ...adding, pictures: yes, folders: yes, pictures_why: yes ? "" : "Not yet." },
    ...list,
  });
  const opened = vi.spyOn(HTMLInputElement.prototype, "click").mockImplementation(() => {});
  shown();
  await userEvent.click(screen.getByRole("textbox", { name: "Message Pip" }));
  opened.mockClear();
  await userEvent.keyboard("{Control>}u{/Control}");
  if (yes) await waitFor(() => expect(opened).toHaveBeenCalledTimes(1));
  else expect(await screen.findByText("Not yet.")).toBeInTheDocument();
  if (!yes) expect(opened).not.toHaveBeenCalled();
});

it("opens the connectors, picks one for the next message, and connects none by that", async () => {
  const { calls } = mockApi({ "/api/heinzel/adding": adding, ...list });
  shown();
  await userEvent.click(screen.getByRole("button", { name: "Add files, photos or connectors" }));
  await userEvent.click(await screen.findByRole("menuitem", { name: /Connectors/ }));
  const pane = await screen.findByRole("dialog", { name: "Connectors" });
  expect(within(pane).getByRole("button", { name: "Connect Strava" })).toBeInTheDocument();
  expect(pane).toHaveTextContent("hz on Mac mini uses them.");
  expect(pane).not.toHaveTextContent("GitHub"); // folded
  await userEvent.click(within(pane).getByRole("button", { name: "Need another way (1)" }));
  expect(pane).toHaveTextContent("It lets in only apps it knows.");
  await userEvent.click(within(pane).getByRole("button", { name: /^P PubMed|^PubMed/ }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByText("with PubMed")).toBeInTheDocument();
  expect(screen.getByRole("textbox")).toHaveFocus();
  expect(calls.every((call) => call.method === "GET")).toBe(true);
  await userEvent.click(screen.getByRole("button", { name: "Leave out PubMed" }));
  expect(screen.queryByText("with PubMed")).not.toBeInTheDocument();
});

function Address() {
  const { pathname, search } = useLocation();
  return <output data-testid="address">{pathname + search}</output>;
}

it("leads to the key of the search service, and to the search of Settings for what is not on the list", async () => {
  const many = Array.from({ length: 10 }, (_, n) => ({
    ...{ ...place, place: `known:${n}`, name: `Helmi ${n}`, state: "ready" },
  }));
  mockApi({
    "/api/heinzel/adding": adding,
    "/api/heinzel/tool-places": { ...list["/api/heinzel/tool-places"], places: many },
    "/api/heinzel/web-search-standing": { service: "Brave Search", key: "missing", says: "", key_page: "" },
  });
  shown(
    <>
      <Field />
      <Address />
    </>,
  );
  const open = async () => {
    await userEvent.click(screen.getByRole("button", { name: "Add files, photos or connectors" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /Connectors/ }));
    return within(await screen.findByRole("dialog", { name: "Connectors" }));
  };
  await userEvent.click(await (await open()).findByRole("button", { name: "Put in the key for Brave Search" }));
  expect(screen.getByTestId("address")).toHaveTextContent("/?settings=web-search");
  const pane = await open();
  await userEvent.type(pane.getByRole("searchbox"), "brave mail");
  await userEvent.click(pane.getByRole("button", { name: "Look for it in Settings" }));
  expect(screen.getByTestId("address")).toHaveTextContent("/?settings=&q=brave%20mail");
});

it("is back in the chat once a connector is there, says so, and has the caret in the field", async () => {
  sessionStorage.setItem("hz.token", "fictional-authority");
  const flow = { id: "f1", name: "known:strava", kind: "mcp", state: "succeeded", message: "", progress: null };
  const answers: Record<string, unknown> = {
    "/api/heinzel/adding": adding,
    ...list,
    "/api/system/connector/connect": flow,
    "/api/system/connector/flow": flow,
  };
  mockApi(answers);
  shown();
  await userEvent.click(screen.getByRole("button", { name: "Add files, photos or connectors" }));
  await userEvent.click(await screen.findByRole("menuitem", { name: /Connectors/ }));
  const pane = await screen.findByRole("dialog", { name: "Connectors" });
  const [key, before] = Object.entries(list)[0] as [string, { places: { name: string }[] }];
  answers[key] = {
    ...before,
    places: before.places.map((place) => (place.name === "Strava" ? { ...place, state: "signed-in" } : place)),
  };
  await userEvent.click(within(pane).getByRole("button", { name: "Connect Strava" }));
  // hz is asked again every second and a half while the browser is open.
  expect(await screen.findByText("Strava is there. Ask me something with it.", {}, { timeout: 4000 })).toBeVisible();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByText("with Strava")).toBeInTheDocument();
  expect(screen.getByRole("textbox")).toHaveFocus();
});

it("leaves out what this chat's AI can't take, and says why in the menu", async () => {
  const why = "This AI can't look at pictures.";
  mockApi({ "/api/heinzel/adding": { ...adding, pictures: false, pictures_why: why, folders: false }, ...list });
  shown();
  await userEvent.click(screen.getByRole("button", { name: "Add files, photos or connectors" }));
  const menu = await screen.findByRole("menu");
  expect(
    within(menu)
      .getAllByRole("menuitem")
      .map((item) => item.textContent),
  ).toHaveLength(2);
  expect(menu).not.toHaveTextContent("Add a folder");
  expect(menu).toHaveTextContent(why);
});

it("offers in an older Heinzel app only what works there, and says that a newer one can do more", async () => {
  mockApi({ "/api/heinzel/adding": adding, ...list });
  vi.stubGlobal("heinzelDesktop", { clientFlavor: "native" });
  shown();
  await userEvent.click(screen.getByRole("button", { name: "Add files, photos or connectors" }));
  const menu = await screen.findByRole("menu");
  expect(
    within(menu)
      .getAllByRole("menuitem")
      .map((item) => item.textContent),
  ).toEqual(["Add a folder", "Connectors2 on"]);
  expect(menu).toHaveTextContent("To choose files here, update the Heinzel app. Dragging them in works.");
  vi.unstubAllGlobals();
});

it("says once where it goes, sends only a photo, and shows it in the bubble", async () => {
  mockApi({ "/api/heinzel/adding": adding, ...list });
  const sent = vi.fn();
  shown(<Field onSend={sent} />);
  const send = screen.getByRole("button", { name: "Send" });
  expect(send).toBeDisabled();
  act(() => setTiles(chat, () => [tileOf({ ...bed, preview: "abc" })]));
  expect(
    await screen.findByText("Goes to Claude when you press Send, not before. Where a photo was taken is removed."),
  ).toBeInTheDocument();
  expect(send).toBeEnabled();
  await userEvent.click(send);
  expect(sent).toHaveBeenCalledWith([bed]);
  expect(screen.queryByRole("list", { name: "Goes with your message" })).not.toBeInTheDocument();
  act(() => setTiles(chat, () => [tileOf(lease)]));
  expect(await screen.findByText("6 pages, 2.4 MB")).toBeInTheDocument();
  expect(screen.queryByText(/Goes to Claude/)).not.toBeInTheDocument();
});

it("takes a pasted picture, and leaves pasted words to the field", async () => {
  mockApi({ "/api/heinzel/adding": adding, ...list });
  shown();
  const field = screen.getByRole("textbox", { name: "Message Pip" });
  const picture = new File(["x"], "image.png", { type: "image/png" });
  // Words from a document bring a picture of themselves along.
  expect(fireEvent.paste(field, { clipboardData: { files: [picture], types: ["Files", "text/plain"] } })).toBe(true);
  expect(fireEvent.paste(field, { clipboardData: { files: [picture], types: ["Files"] } })).toBe(false);
  expect(await screen.findByText("Pasted picture.png")).toBeInTheDocument();
});

it("leaves a paste that does not fit out whole, and says so", async () => {
  mockApi({ "/api/heinzel/adding": adding, ...list });
  shown();
  const field = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Message Pip" });
  await userEvent.type(field, "Hi ");
  const words = (text: string) => ({ clipboardData: { files: [], types: ["text/plain"], getData: () => text } });
  expect(fireEvent.paste(field, words("a".repeat(3_997)))).toBe(true);
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(fireEvent.paste(field, words("a".repeat(3_998)))).toBe(false);
  expect(screen.getByRole("alert")).toHaveTextContent(
    "Not pasted: the message would have 4,001 characters, and one takes 4,000.",
  );
  await userEvent.type(field, "!");
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it("shows a place to let files go, and never lets a file beside the chat take the page away", async () => {
  mockApi({ "/api/heinzel/adding": adding, ...list });
  shown();
  const dataTransfer = { types: ["Files"], files: [new File(["x"], "Note.txt")], items: [], dropEffect: "" };
  const pane = document.querySelector("[data-chat]") as HTMLElement;
  fireEvent.dragOver(pane, { dataTransfer });
  expect(screen.getByText("Drop it here")).toBeInTheDocument();
  expect(fireEvent.drop(document.body, { dataTransfer })).toBe(false);
  await waitFor(() => expect(screen.queryByText("Drop it here")).not.toBeInTheDocument());
  expect(screen.queryByText("Note.txt")).not.toBeInTheDocument();
  fireEvent.drop(pane, { dataTransfer });
  expect(await screen.findByText("Note.txt")).toBeInTheDocument();
  expect(screen.getByRole("textbox")).toHaveFocus();
});

it("has a square that stops in the place of the arrow while an answer comes", async () => {
  mockApi({});
  const stop = vi.fn();
  shown(<Field onStop={stop} />);
  expect(screen.queryByRole("button", { name: "Send" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Stop" }));
  expect(stop).toHaveBeenCalledOnce();
});

it("keeps the name of a thing that was taken away, with nothing to open", () => {
  mockApi({});
  shown(<SentThings sessionId={chat} things={[{ ...lease, here: false }]} />);
  expect(screen.getByRole("list", { name: "Sent with this message" })).toHaveTextContent("Lease.pdfTaken away");
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it("takes a press beside the words into them, and keeps the presses of its buttons", async () => {
  mockApi({ "/api/heinzel/adding": adding, ...list });
  shown();
  const field = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Message Pip" });
  const plus = screen.getByRole("button", { name: "Add files, photos or connectors" });
  // A screen reader and the Tab key meet the words first, as the eye does.
  expect(field.compareDocumentPosition(plus)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  await userEvent.type(field, "Good morning");
  field.setSelectionRange(4, 4);
  field.blur();
  const beside = plus.parentElement as HTMLElement;
  await userEvent.click(beside);
  expect(field).toHaveFocus();
  expect(field.selectionStart).toBe("Good morning".length);
  // Whoever writes in the middle stays there, and a phone's keyboard with them.
  field.setSelectionRange(4, 4);
  const left = vi.fn();
  field.addEventListener("blur", left);
  await userEvent.click(beside);
  expect([field.selectionStart, field.selectionEnd]).toEqual([4, 4]);
  expect(left).not.toHaveBeenCalled();
  await userEvent.click(plus);
  expect(await screen.findByRole("menu", { name: "Add to your message" })).toBeInTheDocument();
  expect(field).not.toHaveFocus();
});

it("takes a press beside the words where the chat stands in a panel of the workspace", async () => {
  mockApi({ "/api/heinzel/adding": adding, ...list });
  shown(
    <div role="tabpanel">
      <Field />
    </div>,
  );
  const field = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Message Pip" });
  await userEvent.type(field, "Good morning");
  field.blur();
  await userEvent.click(
    screen.getByRole("button", { name: "Add files, photos or connectors" }).parentElement as HTMLElement,
  );
  expect(field).toHaveFocus();
});
