import { afterEach, expect, it, vi } from "vitest";
import { ownZone } from "./ownZone";

afterEach(() => vi.restoreAllMocks());

it.each([
  ["+00:00", "UTC"],
  ["-00:00", "UTC"],
  ["", "UTC"],
  ["Europe/Berlin", "Europe/Berlin"],
  ["+01:00", "+01:00"],
])("names the browser zone %j as %s", (reported, expected) => {
  const real = Intl.DateTimeFormat().resolvedOptions();
  vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockReturnValue({ ...real, timeZone: reported });
  expect(ownZone()).toBe(expected);
});
