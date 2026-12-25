import { fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ViewSwitcher } from "@/components/WidgetViews";

const views = ["Now", "Days", "Wind"].map((label) => ({ id: label, label, widget: label }));
const choose = vi.fn();
const scrollTo = vi.fn();
const disconnect = vi.fn();
let width = 0;
let left = 0;
/** The browser says that the strip has another size, which it does only once it has drawn it. */
let resized = () => {};

beforeEach(() => {
  [width, left] = [212, 424];
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resized = callback;
      }
      observe = vi.fn();
      disconnect = disconnect;
    },
  );
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(() => width);
  vi.spyOn(HTMLElement.prototype, "scrollLeft", "get").mockImplementation(() => left);
  vi.spyOn(HTMLElement.prototype, "scrollLeft", "set").mockImplementation((to) => {
    left = to;
  });
  HTMLElement.prototype.scrollTo = scrollTo;
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

const card = () => {
  const { container, unmount } = render(
    <ViewSwitcher title="Weather" views={views} index={2} choose={choose}>
      {(widget) => <p>{widget}</p>}
    </ViewSwitcher>,
  );
  return { strip: container.querySelector("[data-view-strip]") as HTMLElement, unmount };
};

it("stands on its page again when its width changes, and is left alone when only its height does", () => {
  const { unmount } = card();
  resized();
  expect(scrollTo).not.toHaveBeenCalled();
  width = 322;
  resized();
  expect(scrollTo).toHaveBeenCalledExactlyOnceWith({ left: 644, behavior: "instant" });
  unmount();
  expect(disconnect).toHaveBeenCalledOnce();
});

it("takes no scroll of a changing width for a swipe", () => {
  const { strip } = card();
  width = 322;
  fireEvent.scroll(strip); // still where the narrower page was
  expect(choose).not.toHaveBeenCalled();
  resized();
  left = 644;
  fireEvent.scroll(strip);
  expect(choose).not.toHaveBeenCalled();
  left = 322;
  fireEvent.scroll(strip); // a swipe back
  expect(choose).toHaveBeenCalledExactlyOnceWith(1);
});
