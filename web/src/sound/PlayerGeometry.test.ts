import { describe, expect, it } from "vitest";
import { clampToWindow } from "@/lib/placement";
import { fitFloatingWidth, floatingPlayerGeometry, MAX_WIDTH, MIN_WIDTH, resizedWidth } from "./PlayerCard";

it("keeps the complete provider viewport within every narrow window", () => {
  for (let available = 200; available <= 500; available++) {
    const box = floatingPlayerGeometry(available);
    expect(box.width - 2 * box.border).toBeGreaterThanOrEqual(200);
    const at = clampToWindow(800, 800, { width: box.width, height: 244 }, { width: available, height: 400 });
    expect(at.x).toBeGreaterThanOrEqual(0);
    expect(at.x + box.width).toBeLessThanOrEqual(available);
    expect(at.y + 244).toBeLessThanOrEqual(400);
  }
});

describe("window-like resize bounds (030f4)", () => {
  const viewport = { width: 1280, height: 800 };
  it("keeps the width between the provider minimum and the maximum", () => {
    expect(resizedWidth(120, { width: 300, height: 260 }, viewport)).toBe(MIN_WIDTH);
    expect(resizedWidth(2000, { width: 300, height: 100 }, viewport)).toBe(MAX_WIDTH);
    expect(resizedWidth(700, { width: 300, height: 260 }, { width: 640, height: 800 })).toBe(640);
  });
  it("stops growing where the aspect-locked card would leave the window's height", () => {
    // 400 wide and 500 tall: 800px of height allows 640px of width at the same aspect.
    expect(resizedWidth(900, { width: 400, height: 500 }, viewport)).toBe(640);
    // Shrinking is never blocked by height.
    expect(resizedWidth(300, { width: 700, height: 900 }, viewport)).toBe(300);
  });
});

describe("the floating player fits the window's height (landscape phone)", () => {
  it("narrows the card so its aspect-locked video ends inside the window", () => {
    // 482 wide on a 667x375 phone: a 271 px video with 129 px of chrome around it cannot fit 375 - 2 * 8.
    const width = fitFloatingWidth({ width: 482, cardHeight: 400, mediaHeight: 271, viewportHeight: 375 });
    const media = (width * 9) / 16;
    expect(129 + media).toBeLessThanOrEqual(375 - 16);
    expect(width).toBe(Math.floor(((375 - 16 - 129) * 16) / 9));
  });
  it("keeps the width that already fits, in portrait too", () => {
    expect(fitFloatingWidth({ width: 360, cardHeight: 300, mediaHeight: 203, viewportHeight: 844 })).toBe(360);
  });
  it("never shrinks the media below its minimum height", () => {
    // 200 px is the provider's minimum: 356 px of 16:9 width, even if the window is shorter still.
    expect(fitFloatingWidth({ width: 482, cardHeight: 335, mediaHeight: 271, viewportHeight: 240 })).toBe(356);
  });
  it("leaves a card without media alone", () => {
    expect(fitFloatingWidth({ width: 482, cardHeight: 500, mediaHeight: 0, viewportHeight: 375 })).toBe(482);
  });
});
