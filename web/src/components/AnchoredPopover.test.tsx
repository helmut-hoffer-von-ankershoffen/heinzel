import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { AnchoredPopover } from "./AnchoredPopover";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function Example() {
  const anchor = useRef<HTMLButtonElement>(null);
  const [open, show] = useState(false);
  return (
    <>
      <button ref={anchor} type="button" onClick={() => show(true)}>
        Choose
      </button>
      {open && (
        <AnchoredPopover anchor={anchor} role="dialog" aria-label="Choices" into="first" onClose={() => show(false)}>
          <input aria-label="Find a choice" />
        </AnchoredPopover>
      )}
    </>
  );
}

it("fits a dropdown above an edge trigger and focuses its input only after placement", async () => {
  vi.stubGlobal(
    "visualViewport",
    Object.assign(new EventTarget(), { width: 360, height: 640, offsetLeft: 0, offsetTop: 0 }),
  );
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    return this.tagName === "BUTTON" ? new DOMRect(320, 600, 24, 24) : new DOMRect(0, 0, 288, 150);
  });
  const user = userEvent.setup();
  render(<Example />);
  await user.click(screen.getByRole("button", { name: "Choose" }));
  expect(screen.getByRole("dialog", { name: "Choices" })).toHaveStyle({ left: "64px", top: "444px" });
  expect(screen.getByRole("textbox", { name: "Find a choice" })).toHaveFocus();
});

function LateFacts() {
  const [loaded, setLoaded] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setLoaded(true)}>
        Load details
      </button>
      {loaded && <p data-late-facts>Additional runtime details</p>}
      <button type="button">Run action</button>
    </>
  );
}
function MutationExample({ onRender }: { onRender: () => void }) {
  onRender();
  const anchor = useRef<HTMLButtonElement>(null);
  return (
    <>
      <button ref={anchor} type="button">
        Anchor
      </button>
      <AnchoredPopover anchor={anchor} side="above" role="dialog" aria-label="Runtime facts">
        <LateFacts />
      </AnchoredPopover>
    </>
  );
}

it("keeps a bottom action fixed at the first child mutation delivery before resize observation", async () => {
  vi.stubGlobal(
    "visualViewport",
    Object.assign(new EventTarget(), { width: 360, height: 640, offsetLeft: 0, offsetTop: 0 }),
  );
  const resize = vi.fn();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe = resize;
      disconnect = vi.fn();
    },
  );
  const parentRender = vi.fn();
  const measuredPane = vi.fn();
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    if (this.textContent === "Anchor") return new DOMRect(320, 600, 24, 24);
    const dialog = this.closest('[role="dialog"]') as HTMLElement | null;
    if (dialog) {
      const height = dialog.querySelector("[data-late-facts]") ? 194 : 150;
      const top = Number.parseFloat(dialog.style.top) || 0;
      if (this === dialog) {
        measuredPane();
        return new DOMRect(0, top, 288, height);
      }
      return new DOMRect(0, top + height - 30, 100, 24);
    }
    return new DOMRect();
  });
  render(<MutationExample onRender={parentRender} />);
  const action = screen.getByRole("button", { name: "Run action" });
  const before = action.getBoundingClientRect().y;
  const delivery = new Promise<number>((resolve) => {
    const observer = new MutationObserver(() => {
      if (!document.querySelector("[data-late-facts]")) return;
      observer.disconnect();
      resolve(action.getBoundingClientRect().y);
    });
    observer.observe(document.body, { subtree: true, childList: true, characterData: true });
  });
  await userEvent.setup().click(screen.getByRole("button", { name: "Load details" }));
  expect(await delivery).toBe(before);
  expect(screen.getByRole("dialog", { name: "Runtime facts" })).toHaveStyle({ top: "400px" });
  expect(parentRender).toHaveBeenCalledTimes(1);
  expect(measuredPane).toHaveBeenCalledTimes(2);
  expect(resize).toHaveBeenCalled();
});

function Outside({ outsideCloses }: { outsideCloses?: boolean }) {
  const anchor = useRef<HTMLDivElement>(null);
  const [open, show] = useState(false);
  const [pressed, press] = useState(0);
  return (
    <>
      <div ref={anchor}>
        <button type="button" onClick={() => show(!open)}>
          Choose
        </button>
      </div>
      <button type="button" onPointerDown={(event) => event.stopPropagation()} onClick={() => press(pressed + 1)}>
        Elsewhere {pressed}
      </button>
      <p>Plain words</p>
      {open && (
        <AnchoredPopover
          anchor={anchor}
          role="dialog"
          aria-label="Choices"
          into="first"
          outsideCloses={outsideCloses}
          onClose={() => show(false)}
        >
          <button type="button">Inside</button>
        </AnchoredPopover>
      )}
    </>
  );
}

const choices = () => screen.queryByRole("dialog", { name: "Choices" });

it.each(["MouseLeft", "TouchA"])("closes on a press outside it (%s), which does what it would do", async (keys) => {
  const user = userEvent.setup();
  render(<Outside outsideCloses />);
  const opener = screen.getByRole("button", { name: "Choose" });
  await user.click(opener);
  await user.click(screen.getByRole("button", { name: "Inside" }));
  expect(choices()).toBeVisible();
  await user.pointer({ keys: `[${keys}]`, target: screen.getByRole("button", { name: /Elsewhere/ }) });
  expect(choices()).toBeNull();
  // The press counted, and the focus stays with what was pressed.
  const elsewhere = screen.getByRole("button", { name: "Elsewhere 1" });
  await act(() => new Promise((resolve) => setTimeout(resolve)));
  expect(opener).not.toHaveFocus();
  if (keys === "MouseLeft") expect(elsewhere).toHaveFocus();

  await user.click(opener);
  await user.click(screen.getByText("Plain words"));
  expect(choices()).toBeNull();
  await act(() => new Promise((resolve) => setTimeout(resolve)));
  expect(document.body).toHaveFocus();
});

it("is closed by a press on its anchor, not closed and opened again", async () => {
  const user = userEvent.setup();
  render(<Outside outsideCloses />);
  const opener = screen.getByRole("button", { name: "Choose" });
  await user.click(opener);
  await user.click(opener);
  expect(choices()).toBeNull();
});

it("stays open on a press outside it unless it was asked to close", async () => {
  const user = userEvent.setup();
  render(<Outside />);
  await user.click(screen.getByRole("button", { name: "Choose" }));
  await user.click(screen.getByText("Plain words"));
  expect(choices()).toBeVisible();
});
