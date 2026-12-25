// What a person draws on the picture reaches the mark whole, however late the page draws it.
import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Markup } from "./Markup";
import type { Mark } from "./marks";

afterEach(() => vi.restoreAllMocks());

it("keeps the end of a stroke the page had no time to draw yet: nothing under the brush is sent", () => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 100, 50));
  const onMarks = vi.fn((_: Mark[]) => {});
  const picture = { url: "data:image/png;base64,", width: 100, height: 50 };
  render(<Markup picture={picture} name="Card" marks={[]} onMarks={onMarks} onRemove={() => {}} />);
  const canvas = screen.getByRole("img");
  canvas.setPointerCapture = () => {};
  const at = (type: string, clientX: number) =>
    canvas.dispatchEvent(new MouseEvent(type, { bubbles: true, button: 0, clientX, clientY: 10 }));
  act(() => void at("pointerdown", 10));
  // A busy machine: the moves and the release arrive before the page draws again.
  act(() => {
    for (const x of [20, 40, 60]) at("pointermove", x);
    at("pointerup", 70);
  });
  const spots = onMarks.mock.calls[0]?.[0][0]?.spots.map(([x]) => x);
  expect(spots).toEqual([10, 20, 40, 60, 70]);
  // The next stroke begins anew.
  act(() => void at("pointermove", 90));
  expect(onMarks).toHaveBeenCalledOnce();
});
