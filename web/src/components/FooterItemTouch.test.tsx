// A footer pane under a finger: a tap beside it closes it whatever holds the focus, a scroll does not, and on a phone
// its title carries a Close.
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Info } from "lucide-react";
import { afterEach, expect, it, vi } from "vitest";
import { expectPaneStructure } from "@/test/pane";
import { FooterItem } from "./FooterItem";

afterEach(() => vi.unstubAllGlobals());

const phone = (matches: boolean) =>
  vi.stubGlobal("matchMedia", () => ({ matches, addEventListener: () => {}, removeEventListener: () => {} }));

async function openPane() {
  const user = userEvent.setup();
  render(
    <>
      <FooterItem label="Audio" state="ok" icon={Info}>
        <p>Words in the pane</p>
      </FooterItem>
      <p>Beside</p>
      <dialog open>
        <p>Over the page</p>
      </dialog>
    </>,
  );
  const opener = screen.getByRole("button", { name: /Audio/ });
  await user.click(opener);
  const pane = screen.getByRole("region", { name: "Audio" });
  await waitFor(() => expect(pane).toHaveFocus());
  return { user, opener, pane };
}

/** What a touch browser sends for a finger: pointer events, and no mouse event for a part that cannot be pressed. */
function finger(from: Element, to: Element = from, { dy = 0, cancelled = false } = {}) {
  const touch = { pointerType: "touch", isPrimary: true, pointerId: 7, clientX: 20 };
  act(() => {
    fireEvent.pointerDown(from, { ...touch, clientY: 100 });
    if (cancelled) fireEvent.pointerCancel(from, touch);
    fireEvent.pointerUp(to, { ...touch, clientY: 100 + dy });
  });
}

const open = () => screen.queryByRole("region", { name: "Audio" });
const guarded = () => document.body.hasAttribute("data-pane-closing");

it("closes at once on a finger's tap beside it, and keeps the frames deaf a moment longer", async () => {
  phone(true);
  const { pane } = await openPane();
  expect(pane.closest("[data-pane-kept]")).not.toBeNull();
  finger(screen.getByText("Beside"));
  expect(open()).toBeNull();
  expect(guarded()).toBe(true);
  await waitFor(() => expect(guarded()).toBe(false));
});

it("opens again right after such a tap, and drops the guard for the kept pane", async () => {
  phone(true);
  const { user, opener } = await openPane();
  finger(screen.getByText("Beside"));
  await user.click(opener);
  expect(open()).not.toBeNull();
  expect(guarded()).toBe(false);
});

it("leaves no guard behind when it is taken off the page", async () => {
  phone(true);
  await openPane();
  finger(screen.getByText("Beside"));
  cleanup();
  expect(guarded()).toBe(false);
});

it("stays open while the page is scrolled, or a press that began inside ends outside", async () => {
  phone(true);
  const { pane } = await openPane();
  const beside = screen.getByText("Beside");
  finger(beside, beside, { cancelled: true });
  finger(beside, beside, { dy: -120 });
  finger(screen.getByText("Words in the pane"), beside);
  finger(screen.getByText("Over the page"));
  expect(open()).toBe(pane);
});

it("carries a Close for a finger on a small screen, which gives the focus back to the opener", async () => {
  phone(true);
  const { user, opener, pane } = await openPane();
  expectPaneStructure(pane);
  await user.click(screen.getByRole("button", { name: "Close" }));
  expect(open()).toBeNull();
  await waitFor(() => expect(opener).toHaveFocus());
  expect(open()).toBeNull();
});

it("has no Close with a mouse", async () => {
  phone(false);
  await openPane();
  expect(screen.queryByRole("button", { name: "Close" })).toBeNull();
});
