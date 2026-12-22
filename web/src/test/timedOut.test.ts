import { afterAll, expect, it } from "vitest";

// A real test that hangs, in the real runner: `fails` turns its timeout into a pass, and the test after it must not run.
let ran = false;
it.fails("refuses a retry, whether a test, the config or `vitest --retry` asks for it", { retry: 1 }, () => {});
it("runs before anything went wrong", () => {});
it.fails("hangs until its limit", { timeout: 50 }, () => new Promise(() => {}));
it("is skipped, since the one before it may still be running", () => {
  ran = true;
});

afterAll(() => {
  expect(ran).toBe(false);
});
