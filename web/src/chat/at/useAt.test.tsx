// The "@" of the message box: the list filters, the keys choose, and a sign goes with one Backspace. Where the layer
// stands over the letters only a real browser can say.
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { expectAccessible } from "@/test/render";
import { ChatField } from "../add/ChatField";
import { forgetThings, useThings } from "../add/things";
import { moved, type Sign } from "./signs";

const chat = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const all = [
  { ref: "space:2026/offer.pdf", kind: "file", name: "offer.pdf", where: "Files / 2026", change: true },
  { ref: "space:old/offer old.pdf", kind: "file", name: "offer old.pdf", where: "Files / old", change: true },
  { ref: "note:Nele.md", kind: "note", name: "Nele", where: "", change: false },
];
let asked: string[] = [];
let kept: { text: string; signs: Sign[] } = { text: "", signs: [] };
const enter = vi.fn();

function Field() {
  const things = useThings(chat);
  const input = useRef<HTMLTextAreaElement>(null);
  const [state, setState] = useState<{ text: string; signs: Sign[] }>({ text: "", signs: [] });
  kept = state;
  return (
    <div data-chat="">
      <ChatField
        sessionId={chat}
        name="Helmi"
        things={things}
        input={input}
        id="field"
        label="Message to Helmi"
        value={state.text}
        signs={state.signs}
        onSigns={(text, signs) => setState({ text, signs })}
        maxLength={4000}
        placeholder="Write"
        disabled={false}
        onValue={(text) => setState((now) => ({ text, signs: moved(now.text, text, now.signs) }))}
        onKeyDown={(event) => {
          if (event.key !== "Enter") return;
          event.preventDefault(); // as the field of a chat does: Enter sends
          enter();
        }}
        send={{ label: "Send", disabled: false }}
      />
    </div>
  );
}

beforeEach(() => {
  forgetThings();
  enter.mockClear();
  asked = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: Request | string | URL) => {
      const url = new URL(input instanceof Request ? input.url : String(input), "http://localhost");
      const words = url.searchParams.get("words") ?? "";
      if (url.pathname.endsWith("/point-list")) asked.push(words);
      const rows = all.filter((row) => row.name.toLowerCase().includes(words.toLowerCase()));
      return Response.json({ rows, more: false });
    }),
  );
});

const show = () => {
  render(
    <MemoryRouter>
      <Providers client={queryClient()}>
        <Field />
      </Providers>
    </MemoryRouter>,
  );
  return screen.getByLabelText<HTMLTextAreaElement>("Message to Helmi");
};

it("filters while one types, and Enter puts the name into the text and does not send", async () => {
  const user = userEvent.setup();
  const field = show();
  await user.type(field, "Read @");
  expect(await screen.findAllByRole("option")).toHaveLength(3);
  await user.type(field, "off");
  await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(2));
  expect(field).toHaveAttribute("aria-activedescendant", screen.getAllByRole("option")[0]?.id);
  await expectAccessible(document.body);
  await user.keyboard("{ArrowDown}{Enter}");
  expect(enter).not.toHaveBeenCalled();
  expect(kept).toEqual({
    text: "Read @offer old.pdf ",
    signs: [{ ref: "space:old/offer old.pdf", kind: "file", name: "offer old.pdf", start: 5 }],
  });
  expect(screen.queryByRole("listbox")).toBeNull();
  await user.keyboard("{Enter}");
  expect(enter).toHaveBeenCalledOnce();
});

it("takes a sign away with one Backspace, right after it was chosen and later", async () => {
  const user = userEvent.setup();
  const field = show();
  await user.type(field, "Read @nel");
  await screen.findByRole("option", { name: /Nele/ });
  await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(1));
  await user.keyboard("{Tab}");
  expect(kept.text).toBe("Read @Nele ");
  await user.keyboard("{Backspace}");
  expect(kept).toEqual({ text: "Read ", signs: [] });
  await user.type(field, "@nel");
  await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(1));
  await user.click(screen.getByRole("option"));
  await user.type(field, "x{Backspace}{Backspace}");
  expect(kept.text).toBe("Read @Nele");
  expect(kept.signs).toHaveLength(1);
  await user.keyboard("{Backspace}");
  expect(kept).toEqual({ text: "Read ", signs: [] });
});

it("closes with Escape until the next @, and a name typed by hand is only text", async () => {
  const user = userEvent.setup();
  const field = show();
  await user.type(field, "@nel");
  await screen.findByRole("option", { name: /Nele/ });
  await user.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("listbox")).toBeNull());
  await user.type(field, "e");
  expect(screen.queryByRole("listbox")).toBeNull();
  await user.keyboard("{Enter}");
  expect(enter).toHaveBeenCalledOnce();
  expect(kept).toEqual({ text: "@nele", signs: [] });
  await user.type(field, " and @");
  expect(await screen.findAllByRole("option")).toHaveLength(3);
});

it("asks nothing for an address, and says when nothing is called that", async () => {
  const user = userEvent.setup();
  const field = show();
  await user.type(field, "ada@example.com");
  expect(asked).toEqual([]);
  await user.clear(field);
  await user.type(field, "@xyzzy");
  expect(await screen.findByText("Nothing here is called that")).toBeInTheDocument();
  await user.keyboard("{Enter}");
  expect(enter).toHaveBeenCalledOnce();
  await user.type(field, " is it");
  await waitFor(() => expect(screen.queryByText("Nothing here is called that")).toBeNull());
});

it("closes when the field loses the cursor", async () => {
  const user = userEvent.setup();
  const field = show();
  await user.type(field, "@");
  await screen.findAllByRole("option");
  act(() => fireEvent.blur(field));
  await waitFor(() => expect(screen.queryByRole("listbox")).toBeNull());
});

it("opens for words that come without keys, as dictated or pasted ones do", async () => {
  const user = userEvent.setup();
  const field = show();
  await user.click(field);
  // The browser puts the text there itself: no key, and React hears of the cursor only with the next one.
  const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
  act(() => {
    set?.call(field, "Ask @nel");
    field.setSelectionRange(8, 8);
    field.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: "Ask @nel" }));
  });
  expect(await screen.findByRole("option", { name: /Nele/ })).toBeInTheDocument();
});
