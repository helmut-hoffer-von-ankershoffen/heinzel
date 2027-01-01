import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { expect, it, vi } from "vitest";

it.each([
  { supportsGuestSafari: false, button: "external", message: "browser-external" },
  { supportsGuestSafari: true, button: "fallback", message: "browser-external" },
  { supportsGuestSafari: true, button: "safari", message: "browser-safari" },
  { supportsGuestSafari: false, button: "safari", message: null },
])("routes trusted $button clicks once with Safari support $supportsGuestSafari", async ({ supportsGuestSafari, button, message }) => {
  const source = ["WorkspaceView", "NativePrompt", "TitleBarDragLayout", "Navigation"]
    .map((name) => readFileSync(`../apple/App/${name}.swift`, "utf8"))
    .join("\n");
  const start = source.indexOf("    let guestOpenPending = false;");
  const end = source.indexOf('    addEventListener("pointerdown", activate, true);', start);
  expect(start).toBeGreaterThanOrEqual(0);
  expect(end).toBeGreaterThan(start);
  let finish!: (result: boolean) => void;
  const pending = new Promise<boolean>((resolve) => {
    finish = resolve;
  });
  const postMessage = vi.fn(() => pending);
  const dispatchEvent = vi.fn((_event: { type: string }) => undefined);
  class Element {
    readonly attribute = `data-heinzel-browser-${button}`;
    closest(selectors: string) {
      return selectors.split(", ").includes(`button[${this.attribute}]`) ? this : null;
    }
    hasAttribute(name: string) {
      return name === this.attribute;
    }
  }
  class HTMLButtonElement extends Element {
    disabled = false;
  }
  class Event {
    constructor(public type: string) {}
  }
  const context = {
    supportsGuestSafari,
    Element,
    HTMLButtonElement,
    Event,
    window: { dispatchEvent, webkit: { messageHandlers: { heinzelExternalLink: { postMessage } } } },
  };
  const openGuest = runInNewContext(`${source.slice(start, end)}\nopenGuest`, context) as (event: unknown) => void;
  const click = (isTrusted = true) => ({
    isTrusted,
    button: 0,
    defaultPrevented: false,
    target: new HTMLButtonElement(),
    preventDefault: vi.fn(),
    stopImmediatePropagation: vi.fn(),
  });
  openGuest(click(false));
  expect(postMessage).not.toHaveBeenCalled();
  const first = click();
  const duplicate = click();
  openGuest(first);
  if (message === null) {
    expect(postMessage).not.toHaveBeenCalled();
    expect(first.preventDefault).not.toHaveBeenCalled();
    return;
  }
  openGuest(duplicate);
  expect(postMessage).toHaveBeenCalledWith(message);
  expect(postMessage).toHaveBeenCalledTimes(1);
  expect(duplicate.stopImmediatePropagation).toHaveBeenCalledOnce();
  expect(dispatchEvent.mock.calls.map(([event]) => event.type)).toEqual(["heinzel-guest-external-started"]);
  finish(true);
  await pending;
  await Promise.resolve();
  expect(dispatchEvent.mock.calls.map(([event]) => event.type)).toEqual(["heinzel-guest-external-started"]);
  openGuest(click());
  expect(postMessage).toHaveBeenCalledTimes(2);
});
