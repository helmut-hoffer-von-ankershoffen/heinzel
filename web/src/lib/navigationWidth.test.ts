import { describe, expect, it } from "vitest";
import { navigationWidth } from "./navigationWidth";

const room = { rem: 16, room: 1556, beside: 864, player: false, fixedRow: false };

describe("the left column's width", () => {
  it("starts at 16 rem and stays within its bounds", () => {
    expect(navigationWidth(null, room)).toEqual({ width: 256, min: 232, max: 480, initial: 256 });
    expect(navigationWidth(90, room).width).toBe(232);
    expect(navigationWidth(900, room).width).toBe(480);
  });

  it("never pushes the chat below the page, and leaves a narrow page its room", () => {
    expect(navigationWidth(480, { ...room, room: 1236 }).width).toBe(1236 - 864);
    expect(navigationWidth(480, { ...room, room: 856 }).width).toBe(342);
    // What is remembered fits the window it is shown in, down to the first width.
    expect(navigationWidth(480, { ...room, room: 600 }).width).toBe(256);
  });

  it("holds a docked player's frame and the Mac window's own buttons", () => {
    expect(navigationWidth(233, { ...room, player: true })).toMatchObject({ width: 357, min: 357 });
    expect(navigationWidth(233, { ...room, fixedRow: true })).toMatchObject({ width: 256, min: 256 });
    expect(navigationWidth(420, { ...room, player: true }).width).toBe(420);
  });
});
