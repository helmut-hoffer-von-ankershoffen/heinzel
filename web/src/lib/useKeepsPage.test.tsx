import { render } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { useKeepsPage } from "./useKeepsPage";

function Strip({ page }: { page: number }) {
  const strip = useRef<HTMLDivElement>(null);
  useKeepsPage(strip, page);
  return <div ref={strip} data-testid="strip" />;
}

afterEach(() => vi.unstubAllGlobals());

it("stands on its page again when its width changes, and is left alone when only its height does", () => {
  let changed = () => {};
  const disconnect = vi.fn();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        changed = callback;
      }
      observe = vi.fn();
      disconnect = disconnect;
    },
  );
  let width = 330;
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(() => width);
  const { getByTestId, rerender, unmount } = render(<Strip page={0} />);
  const scrollTo = vi.fn();
  getByTestId("strip").scrollTo = scrollTo;
  rerender(<Strip page={2} />);
  changed();
  expect(scrollTo).not.toHaveBeenCalled();
  width = 262;
  changed();
  expect(scrollTo).toHaveBeenCalledExactlyOnceWith({ left: 524, behavior: "instant" });
  unmount();
  expect(disconnect).toHaveBeenCalledOnce();
});
