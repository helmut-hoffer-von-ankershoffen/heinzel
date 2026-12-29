import { expect, it } from "vitest";
import { fitted, moved, zoomed } from "./zoom";

const room = { width: 400, height: 800 };
const picture = { width: 1000, height: 500 };
const middle = { x: 200, y: 400 };

it("shows all of it first, in the middle, and a small one at most twice as large", () => {
  expect(fitted(picture, room)).toEqual({ scale: 0.4, x: 0, y: 300 });
  expect(fitted({ width: 50, height: 50 }, room)).toEqual({ scale: 2, x: 150, y: 350 });
});

it("keeps what is under the fingers where it is", () => {
  const at = zoomed({ scale: 1, x: -300, y: 150 }, 2, middle, picture, room);
  expect(at.scale).toBe(2);
  expect((200 - at.x) / at.scale).toBe(500);
});

it("ends at all of it and at eight times, and never leaves the window", () => {
  const whole = fitted(picture, room);
  expect(zoomed(whole, 0.01, middle, picture, room)).toEqual(whole);
  expect(zoomed(whole, 1000, middle, picture, room).scale).toBe(8);
  const near = zoomed(whole, 5, middle, picture, room);
  expect(moved(near, { x: 9e9, y: 9e9 }, picture, room)).toMatchObject({ x: 0, y: 0 });
  expect(moved(near, { x: -9e9, y: 0 }, picture, room).x).toBe(400 - 2000);
});
