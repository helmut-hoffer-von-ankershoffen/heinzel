import assert from "node:assert/strict";
import { test } from "vitest";
import { scaled, timeoutScale } from "./timing.mjs";

test("waits scale by the shared test variable and never shrink", () => {
  assert.equal(scaled(30000, {}), 30000);
  assert.equal(scaled(30000, { HZ_TEST_TIMEOUT_SCALE: "3" }), 90000);
  for (const bad of ["", "abc", "0.5", "-2", "NaN", "Infinity"])
    assert.equal(timeoutScale({ HZ_TEST_TIMEOUT_SCALE: bad }), 1, bad);
});
