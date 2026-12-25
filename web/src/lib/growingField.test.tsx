import { render } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { cursorToEnd, useGrowingField } from "./growingField";

function Box({ text, on = true }: { text: string; on?: boolean }) {
  const field = useRef<HTMLTextAreaElement>(null);
  useGrowingField(field, text, on);
  return (
    <div>
      <textarea ref={field} aria-label="box" value={text} readOnly />
    </div>
  );
}

/** Twenty pixels a line, and a frame of one pixel on each side. */
const lines = (element: HTMLElement) => (element as HTMLTextAreaElement).value.split("\n").length;
afterEach(() => vi.restoreAllMocks());
function sizes(width = 200) {
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(width);
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(42);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(40);
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockImplementation(function (this: HTMLElement) {
    return 20 * lines(this);
  });
}
const height = (box: HTMLElement) => box.style.getPropertyValue("--text-height");

it("is as high as its text, and leaves nothing else changed", () => {
  sizes();
  const { getByLabelText, rerender } = render(<Box text={"a\nb\nc"} />);
  const box = getByLabelText("box");
  expect(height(box)).toBe("62px");
  rerender(<Box text="a" />);
  expect(height(box)).toBe("22px");
  expect(box.style.height).toBe("");
  expect(box.parentElement?.style.height).toBe("");
});

it("measures nothing while it is hidden or not asked to grow", () => {
  sizes(0);
  expect(height(render(<Box text={"a\nb"} />).getByLabelText("box"))).toBe("");
  vi.restoreAllMocks();
  sizes();
  expect(height(render(<Box text={"a\nb"} on={false} />).getAllByLabelText("box")[0] as HTMLElement)).toBe("");
});

it("puts the cursor after the text", () => {
  const box = document.createElement("textarea");
  box.value = "Tell me about uv.\n";
  box.setSelectionRange(0, 0);
  cursorToEnd(box);
  expect(box.selectionStart).toBe(box.value.length);
});
