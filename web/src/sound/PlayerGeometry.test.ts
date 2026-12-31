import { describe, expect, it } from "vitest";
import { clampToWindow } from "@/lib/placement";
import { fitFloatingWidth, floatingPlayerGeometry, MAX_WIDTH, MIN_WIDTH, playerBand, resizedWidth } from "./PlayerCard";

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

describe("the floating player stays below the top bar", () => {
  it("starts its band at the top bar's lower edge, so the navigation button stays free", () => {
    const bar = document.createElement("header");
    bar.className = "workspace-topbar";
    bar.getBoundingClientRect = () => new DOMRect(0, 0, 667, 48);
    document.body.append(bar);
    try {
      const view = { left: 0, top: 0, width: 667, height: 375 };
      expect(playerBand(view)).toEqual({ left: 0, top: 48, width: 667, height: 327 });
      // A card placed over the bar is moved below it, and a tall one never above it.
      expect(clampToWindow(12, 8, { width: 480, height: 300 }, playerBand(view)).y).toBe(48);
      // Fitting into that band: the album art may shrink further than a video, whose provider needs 200 px.
      const art = fitFloatingWidth({
        width: 480,
        cardHeight: 470,
        mediaHeight: 270,
        viewportHeight: 327,
        minMediaHeight: 96,
      });
      expect(art).toBe(Math.floor((327 - 16 - 200) * (16 / 9)));
    } finally {
      bar.remove();
    }
  });
  it("ends above a phone's bar at the bottom, which holds the navigation there", () => {
    const row = document.createElement("nav");
    row.dataset.phoneNavigation = "";
    row.getBoundingClientRect = () => new DOMRect(0, 796, 300, 48);
    document.body.append(row);
    try {
      const view = { left: 0, top: 0, width: 390, height: 844 };
      expect(playerBand(view)).toEqual({ left: 0, top: 0, width: 390, height: 796 });
      // A card dropped on the bar goes back up, whole.
      expect(clampToWindow(12, 700, { width: 366, height: 300 }, playerBand(view)).y).toBe(496);
    } finally {
      row.remove();
    }
  });
  it("leaves the landscape menu above the visualiser free when the quick links are gone", () => {
    const row = document.createElement("div");
    row.dataset.footerMenu = "";
    row.getBoundingClientRect = () => new DOMRect(0, 247, 667, 48);
    document.body.append(row);
    try {
      expect(playerBand({ left: 0, top: 0, width: 667, height: 375 }).height).toBe(247);
    } finally {
      row.remove();
    }
  });
  it("is the whole window without a top bar", () => {
    expect(playerBand({ left: 0, top: 0, width: 390, height: 844 })).toEqual({
      left: 0,
      top: 0,
      width: 390,
      height: 844,
    });
  });
});
