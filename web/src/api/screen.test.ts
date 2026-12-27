import { afterEach, expect, it, vi } from "vitest";
import { screen } from "./screen";

const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 27_2 like Mac OS X)";
const MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)";

afterEach(() => vi.unstubAllGlobals());

it.each([
  ["native", IPHONE, "iPhone", 5, "iphone-app"],
  ["native", MAC, "MacIntel", 5, "ipad-app"],
  ["native", MAC, "MacIntel", 0, "mac-app"],
  ["electron", MAC, "MacIntel", 0, "desktop-app"],
  [undefined, IPHONE, "iPhone", 5, "phone-browser"],
  [undefined, MAC, "MacIntel", 0, "browser"],
])("in %s, %s, %s with %i touch points it is %s", (clientFlavor, userAgent, platform, maxTouchPoints, said) => {
  vi.stubGlobal("navigator", { userAgent, platform, maxTouchPoints });
  if (clientFlavor) vi.stubGlobal("heinzelDesktop", { clientFlavor });
  expect(screen()).toBe(said);
});
