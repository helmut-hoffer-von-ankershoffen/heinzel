import { expect, it } from "vitest";
import { seen, shortFolder } from "./words";

it("writes out what nobody would see, and leaves every letter alone", () => {
  expect(seen("Grüße, 猫 und 🐈")).toBe("Grüße, 猫 und 🐈");
  expect(seen("a\u200bb\u202ec")).toBe("a\\u{200b}b\\u{202e}c");
});

it("shortens only the person's own home folder", () => {
  expect(shortFolder("/Users/ada/blog", "/Users/ada")).toBe("~/blog");
  expect(shortFolder("/Users/ada", "/Users/ada")).toBe("~");
  expect(shortFolder("/Users/adam/blog", "/Users/ada")).toBe("/Users/adam/blog");
  expect(shortFolder("/srv", "/")).toBe("/srv");
});
