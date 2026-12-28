// Where something opens over the chat, and how it leaves: Escape, a press beside it, its handle, a finger.
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useCallback, useRef, useState } from "react";
import { expect, it } from "vitest";
import { type Form, Frame } from "./Frame";

function Chat({ form }: { form: Form }) {
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const close = useCallback(() => setOpen(false), []);
  return (
    <div>
      <button ref={button} type="button" onClick={() => setOpen(!open)}>
        Look inside
      </button>
      {open && (
        <Frame form={form} label="Inside Helmi" opener={button} onClose={close}>
          <p>Inside</p>
        </Frame>
      )}
      <textarea aria-label="Message" />
    </div>
  );
}
const panel = () => screen.queryByRole("complementary", { name: "Inside Helmi" });
const open = async (form: Form) => {
  const user = userEvent.setup();
  render(<Chat form={form} />);
  await user.click(screen.getByRole("button", { name: "Look inside" }));
  expect(panel()).toBeInTheDocument();
  return user;
};

it.each(["above", "sheet"] as const)("%s covers the chat: Escape closes it, and the focus returns", async (form) => {
  const user = await open(form);
  expect(panel()).toHaveFocus();
  await user.keyboard("{Escape}");
  expect(panel()).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Look inside" })).toHaveFocus();
});

it.each(["above", "sheet"] as const)("%s closes on a press beside it", async (form) => {
  await open(form);
  fireEvent.click(document.querySelector("[data-inside-backdrop]") as Element);
  expect(panel()).not.toBeInTheDocument();
});

it("stands beside the chat and leaves the keyboard where it is", async () => {
  const user = await open("column");
  expect(panel()).not.toHaveFocus();
  await user.click(screen.getByRole("textbox", { name: "Message" }));
  await user.keyboard("{Escape}");
  expect(panel()).toBeInTheDocument();
});

it("has a handle for whoever can't drag", async () => {
  const user = await open("sheet");
  await user.click(screen.getByRole("button", { name: "Close" }));
  expect(panel()).not.toBeInTheDocument();
});

let clock = 0;
const touch = (type: string, x: number, y: number) => {
  const event = new Event(type, { bubbles: true, cancelable: true });
  clock += 200; // slow enough to be no flick
  Object.defineProperty(event, "timeStamp", { value: clock });
  Object.defineProperty(event, "touches", { value: type === "touchend" ? [] : [{ clientX: x, clientY: y }] });
  fireEvent(panel() as Element, event);
};

it("follows a finger away as a sheet, and springs back after a short pull", async () => {
  await open("sheet");
  Object.defineProperty(panel(), "offsetHeight", { value: 600 });
  Object.defineProperty(panel(), "offsetWidth", { value: 400 });
  const pull = (by: number) => {
    touch("touchstart", 50, 20);
    for (const part of [0.1, 0.5, 1]) touch("touchmove", 50, 20 + by * part);
  };
  pull(60);
  expect(panel()?.style.transform).not.toBe("");
  touch("touchend", 0, 0);
  expect(panel()).toBeInTheDocument();
  expect(panel()?.style.transform).toBe("");
  pull(380);
  touch("touchend", 0, 0);
  await expect.poll(panel).toBeNull();
});
