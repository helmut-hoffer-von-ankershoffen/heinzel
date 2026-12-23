import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { expect, it, vi } from "vitest";
import { usePaneFocus } from "./paneFocus";

type Kind = "region" | "menu" | "dialog" | "tooltip";

const INTO = { region: "pane", dialog: "pane", menu: "first", tooltip: "none" } as const;

/** A button and what it opens: closed by Escape, by its own Close, and by a press beside it. */
function Opens({ name, kind = "region", children }: { name: string; kind?: Kind; children?: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        {name}
      </button>
      {open && (
        <Pane name={name} kind={kind} onClose={() => setOpen(false)}>
          {children}
        </Pane>
      )}
    </>
  );
}

function Pane({
  name,
  kind,
  onClose,
  children,
}: {
  name: string;
  kind: Kind;
  onClose: () => void;
  children?: ReactNode;
}) {
  const box = useRef<HTMLElement>(null);
  usePaneFocus({ open: true, pane: box, onClose, into: INTO[kind] });
  useEffect(() => {
    const beside = (event: Event) => !box.current?.contains(event.target as Node) && onClose();
    window.addEventListener("mousedown", beside);
    return () => window.removeEventListener("mousedown", beside);
  });
  const named = { role: kind, "aria-label": name, "aria-modal": kind === "dialog" || undefined };
  return (
    <section ref={box} {...named}>
      <p>{`About ${name}`}</p>
      <button type="button" onClick={onClose}>{`Close ${name}`}</button>
      {children}
    </section>
  );
}

/** A menu whose entry opens a dialog in its place. */
function MenuWithDialog() {
  const [open, setOpen] = useState<"menu" | "dialog" | null>(null);
  return (
    <>
      <button type="button" onClick={() => setOpen("menu")}>
        Account
      </button>
      {open === "menu" && (
        <Pane name="Entries" kind="menu" onClose={() => setOpen(null)}>
          <button type="button" onClick={() => setOpen("dialog")}>
            Settings
          </button>
        </Pane>
      )}
      {open === "dialog" && <Pane name="Settings" kind="dialog" onClose={() => setOpen(null)} />}
    </>
  );
}

/** A click as WebKit does it: the button is pressed, and nothing has the focus. */
const click = (name: string) => {
  const button = screen.getByRole("button", { name });
  fireEvent.pointerDown(button);
  fireEvent.mouseDown(button);
  (document.activeElement as HTMLElement | null)?.blur();
  fireEvent.pointerUp(button);
  fireEvent.mouseUp(button);
  button.focus(); // pressFocus.ts, before the app's own handlers
  fireEvent.click(button);
};
const pressEscape = () => fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });

it("takes the focus when it opens, and gives it back to its button on Escape", async () => {
  render(<Opens name="Facts" />);
  click("Facts");
  expect(screen.getByRole("region", { name: "Facts" })).toHaveFocus();
  pressEscape();
  expect(screen.queryByRole("region")).toBeNull();
  await waitFor(() => expect(screen.getByRole("button", { name: "Facts" })).toHaveFocus());
});

it("closes on Escape while nothing has the focus, as after a click on plain text", async () => {
  render(<Opens name="Facts" />);
  click("Facts");
  (document.activeElement as HTMLElement).blur();
  fireEvent.keyDown(document.body, { key: "Escape" });
  expect(screen.queryByRole("region")).toBeNull();
  await waitFor(() => expect(screen.getByRole("button", { name: "Facts" })).toHaveFocus());
});

it("focuses the first entry of a menu, and closes the one opened last first", async () => {
  render(
    <Opens name="Outer">
      <Opens name="Inner" kind="menu" />
    </Opens>,
  );
  click("Outer");
  click("Inner");
  expect(screen.getByRole("button", { name: "Close Inner" })).toHaveFocus();
  pressEscape();
  expect(screen.queryByRole("menu")).toBeNull();
  await waitFor(() => expect(screen.getByRole("button", { name: "Inner" })).toHaveFocus());
  pressEscape();
  expect(screen.queryByRole("region")).toBeNull();
  await waitFor(() => expect(screen.getByRole("button", { name: "Outer" })).toHaveFocus());
});

it("goes back to the menu's button when the entry that opened a dialog is gone", async () => {
  render(<MenuWithDialog />);
  click("Account");
  click("Settings");
  expect(screen.getByRole("dialog", { name: "Settings" })).toHaveFocus();
  pressEscape();
  await waitFor(() => expect(screen.getByRole("button", { name: "Account" })).toHaveFocus());
});

it("lets a press beside a pane move on, and gives the focus back after one beside a dialog", async () => {
  vi.useFakeTimers();
  try {
    render(
      <>
        <Opens name="Facts" />
        <Opens name="Question" kind="dialog" />
      </>,
    );
    for (const [name, back] of [
      ["Facts", document.body],
      ["Question", screen.getByRole("button", { name: "Question" })],
    ] as const) {
      click(name);
      fireEvent.mouseDown(document.body);
      expect(screen.queryByText(`About ${name}`)).toBeNull();
      vi.runAllTimers();
      expect(back).toHaveFocus();
      fireEvent.mouseUp(document.body);
    }
  } finally {
    vi.useRealTimers();
  }
});

it("neither takes nor gives back the focus for a preview", () => {
  vi.useFakeTimers();
  try {
    render(<Opens name="Hint" kind="tooltip" />);
    fireEvent.click(screen.getByRole("button", { name: "Hint" }));
    expect(document.body).toHaveFocus();
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(screen.queryByRole("tooltip")).toBeNull();
    vi.runAllTimers();
    expect(document.body).toHaveFocus();
  } finally {
    vi.useRealTimers();
  }
});

it("never takes the focus from whoever has moved on", () => {
  vi.useFakeTimers();
  try {
    render(
      <>
        <Opens name="Facts" />
        <input aria-label="Message" />
      </>,
    );
    click("Facts");
    const field = screen.getByRole("textbox", { name: "Message" });
    field.focus();
    pressEscape();
    expect(screen.queryByRole("region")).toBeNull();
    vi.runAllTimers();
    expect(field).toHaveFocus();
  } finally {
    vi.useRealTimers();
  }
});

it("leaves Escape to a field that keeps it, and to a word still being composed", () => {
  render(
    <Opens name="Facts">
      <input aria-label="Name" onKeyDown={(event) => event.key === "Escape" && event.preventDefault()} />
    </Opens>,
  );
  click("Facts");
  fireEvent.keyDown(screen.getByRole("textbox", { name: "Name" }), { key: "Escape" });
  fireEvent.keyDown(screen.getByRole("region"), { key: "Escape", isComposing: true });
  expect(screen.getByRole("region")).toBeInTheDocument();
});
