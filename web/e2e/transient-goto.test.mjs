import assert from "node:assert/strict";
import { test } from "vitest";
import { gotoWithRetry, netCode } from "./transient-goto.mjs";

const failing = (code, times) => {
  let calls = 0;
  return {
    get calls() {
      return calls;
    },
    async goto() {
      if (++calls <= times) throw new Error(`page.goto: ${code} at http://127.0.0.1:1/#secret`);
      return "ok";
    },
  };
};

test("a transient connection failure is retried and then succeeds", async () => {
  const page = failing("net::ERR_CONNECTION_REFUSED", 2);
  assert.equal(await gotoWithRetry(page, "x", {}, { delayMs: 1 }), "ok");
  assert.equal(page.calls, 3);
});

test("a persistent failure surfaces after the attempts", async () => {
  const page = failing("net::ERR_CONNECTION_RESET", 9);
  await assert.rejects(gotoWithRetry(page, "x", {}, { attempts: 2, delayMs: 1 }));
  assert.equal(page.calls, 2);
});

test("any other failure is not retried", async () => {
  const page = failing("net::ERR_CERT_INVALID", 9);
  await assert.rejects(gotoWithRetry(page, "x", {}, { delayMs: 1 }));
  assert.equal(page.calls, 1);
});

test("the code never carries the URL", () => {
  assert.equal(netCode(new Error("page.goto: net::ERR_FOO_BAR at http://h/#secret")), "net::ERR_FOO_BAR");
  assert.equal(netCode(new Error("boom http://h/#secret")), "");
});
