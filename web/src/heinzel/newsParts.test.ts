import { expect, it } from "vitest";
import { keys } from "@/api/keys";
import { isTold } from "./newsParts";

it("knows an answer by its area as well: another one with a kind of the same name is not told", () => {
  expect(isTold(keys.heinzel.sessions)).toBe(true);
  expect(isTold(["plugins", "sessions"])).toBe(false);
  expect(isTold(keys.system.config.show)).toBe(true);
  expect(isTold(["heinzel", "config"])).toBe(false);
});
