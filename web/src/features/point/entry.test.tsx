// The first press on "Suggest a change": something is on screen at once, whether the picker is loaded or not (abkh4).
// React's `lazy` in a `Suspense` held a picker back for 300 ms that had long been loaded.

import { act, render, screen } from "@testing-library/react";
import { Component, type ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { base } from "@/test/chat";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { Loaded, part } from "./Loaded";
import { shownOnTop } from "./onTop";
import { resetPoint, startPointing } from "./store";

const network = vi.hoisted(() => {
  let answer = () => {};
  const held = new Promise<void>((resolve) => {
    answer = resolve;
  });
  return { asked: 0, held, answer };
});
vi.mock("./Point", async (original) => {
  network.asked++;
  await network.held;
  return original();
});

const picker = () => screen.queryByRole("dialog", { name: "Pick what should be different" });
const opening = () => screen.queryByText("Suggest a change is opening…", { selector: "[aria-hidden]" });
const spoken = () => screen.queryByText("Suggest a change is opening…", { selector: "[role=status]" });
let quiet = () => {};

// jsdom has neither; the app cancels its wait as it goes, after every test's own end.
window.requestIdleCallback = (then) => {
  quiet = () => then({ didTimeout: false, timeRemaining: () => 50 });
  return 1;
};
window.cancelIdleCallback = () => {};

beforeEach(() => {
  document.elementsFromPoint = () => [];
  mockApi({ ...base, "/api/suggest/ready": { ready: true, tracker: "ACME Tracker", project: "ACME" } });
});
afterEach(() => {
  act(resetPoint);
  Reflect.deleteProperty(document, "elementsFromPoint");
});

it("loads the picker in a quiet moment, and says that it opens when pressed before it is there", async () => {
  renderAt("/");
  await screen.findByRole("button", { name: "Suggest a change" });
  expect(network.asked).toBe(0);
  quiet();
  await vi.waitFor(() => expect(network.asked).toBe(1));

  act(startPointing);
  expect(opening()).toBeVisible(); // in the same moment, nothing awaited
  // A screen reader speaks what changes in a status line it knows, not one that comes with its words.
  const line = opening()?.parentElement?.querySelector("[role=status]");
  expect(line).toBeEmptyDOMElement();
  await vi.waitFor(() => expect(spoken()).toBe(line));
  expect(picker()).toBeNull();
  network.answer();
  await vi.waitFor(() => expect(picker()).toBeInTheDocument());
  expect(opening()).toBeNull();
});

it("shows the picker in the very moment of the press once it is loaded", async () => {
  renderAt("/");
  await screen.findByRole("button", { name: "Suggest a change" });
  expect(picker()).toBeNull();
  act(startPointing);
  expect(picker()).toBeInTheDocument();
  expect(opening()).toBeNull();
});

it("waits with a picker whose dialog went in the same moment, where a browser refuses to show it", () => {
  const shown = vi.fn();
  const element = Object.assign(document.createElement("div"), {
    matches: () => false,
    showPopover: () => {
      if (!element.isConnected) throw new DOMException("not in a page", "InvalidStateError");
      shown();
    },
  });
  document.createElement("dialog").append(element);
  shownOnTop(element);
  expect(shown).not.toHaveBeenCalled();
  document.body.append(element);
  shownOnTop(element);
  expect(shown).toHaveBeenCalledOnce();
  element.remove();
});

class Caught extends Component<{ children: ReactNode }, { said: string }> {
  override state = { said: "" };
  static getDerivedStateFromError = (error: Error) => ({ said: error.message });
  override render = () => this.state.said || this.props.children;
}

it("asks again after a try that failed, and tells the page's error screen when it is needed and fails", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const load = vi.fn().mockRejectedValue(new Error("no network"));
  const wanted = part<object>(load);
  await expect(wanted.load()).rejects.toThrow("no network");
  render(
    <Caught>
      <Loaded of={wanted} props={{}} />
    </Caught>,
  );
  expect(await screen.findByText("no network")).toBeInTheDocument();
  expect(load).toHaveBeenCalledTimes(2);
  load.mockResolvedValue({ default: () => "there" });
  render(<Loaded of={wanted} props={{}} />);
  expect(await screen.findByText("there")).toBeInTheDocument();
});
