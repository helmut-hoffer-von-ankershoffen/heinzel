import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { placeNotices, useNoticePlace } from "./noticePlace";

const rect = (left: number, top: number, right: number, bottom: number) =>
  ({ left, top, right, bottom, width: right - left, height: bottom - top }) as DOMRect;
function box(at: DOMRect, inside: Record<string, DOMRect> = {}) {
  const made = document.createElement("div");
  made.getBoundingClientRect = () => at;
  for (const [mark, where] of Object.entries(inside)) {
    const part = made.appendChild(document.createElement("div"));
    if (mark === "head") part.className = "chat-panel-header";
    else part.setAttribute("data-chat-foot", "");
    part.getBoundingClientRect = () => where;
  }
  return made;
}

beforeEach(() => {
  vi.stubGlobal("innerWidth", 1440);
  vi.stubGlobal("innerHeight", 900);
});
afterEach(() => {
  act(() => placeNotices(null));
  vi.unstubAllGlobals();
});

it("stands at the foot of the page, left of the chat", () => {
  placeNotices({ box: box(rect(56, 48, 900, 868)), at: "page" });
  const { result } = renderHook(() => useNoticePlace(true));
  expect(result.current).toMatchObject({ right: 556, bottom: 48, width: 384, top: "auto" });
});

it("stands below the head of a chat that is alone, over its answers and not over what is inside the Heinzel", () => {
  const { result } = renderHook(() => useNoticePlace(true));
  expect(result.current).toBeUndefined();
  const [head, foot] = [rect(56, 0, 1440, 48), rect(56, 800, 1080, 900)];
  act(() => placeNotices({ box: box(rect(56, 0, 1440, 900), { head, foot }), at: "chat" }));
  expect(result.current).toMatchObject({ right: 376, top: 56, width: 384, bottom: "auto" });
});

it("measures nothing while there is no notice", () => {
  const page = box(rect(0, 0, 10, 10));
  const read = vi.spyOn(page, "getBoundingClientRect");
  placeNotices({ box: page, at: "page" });
  expect(renderHook(() => useNoticePlace(false)).result.current).toBeUndefined();
  expect(read).not.toHaveBeenCalled();
});
