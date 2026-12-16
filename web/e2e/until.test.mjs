import assert from "node:assert/strict";
import { test } from "vitest";
import { until } from "./until.mjs";

// Playwright's words for WebKit's failure as main run 49679276519 met them (pwa-reconnect.mjs:54).
const internal = () => Promise.reject(new Error("page.evaluate: TypeError: Internal error"));

test("WebKit's transient Internal error is asked again and logged, inside the deadline", async () => {
  const logged = [];
  let calls = 0;
  const answer = await until(() => (++calls < 3 ? internal() : Promise.resolve("paired")), {
    timeout: 1000,
    interval: 1,
    message: "never paired",
    log: (line) => logged.push(line),
  });
  assert.equal(answer, "paired");
  assert.equal(calls, 3);
  assert.equal(logged.length, 2);
  assert.match(logged[0], /never paired.*page\.evaluate: TypeError: Internal error/);
});

test("any other error ends the poll at once and is not logged as retried", async () => {
  for (const words of [
    "page.evaluate: TypeError: undefined is not an object",
    "page.evaluate: Target page, context or browser has been closed",
    "Internal error",
  ]) {
    const logged = [];
    let calls = 0;
    await assert.rejects(
      until(
        () => {
          calls += 1;
          return Promise.reject(new Error(words));
        },
        { timeout: 1000, interval: 1, message: "never", log: (line) => logged.push(line) },
      ),
      (error) => error.message === words,
    );
    assert.equal(calls, 1, words);
    assert.deepEqual(logged, [], words);
  }
});

test("an Internal error that never stops still times out at the deadline, with the last error as its cause", async () => {
  const started = Date.now();
  let calls = 0;
  await assert.rejects(
    until(
      () => {
        calls += 1;
        return internal();
      },
      { timeout: 50, interval: 5, message: "never paired", log: () => undefined },
    ),
    (error) => error.message === "never paired" && /Internal error/.test(String(error.cause?.message)),
  );
  const took = Date.now() - started;
  assert.ok(took >= 50, `gave up after ${took} ms, before the deadline`);
  assert.ok(took < 1000, `kept polling ${took} ms, far past the deadline`);
  assert.ok(calls > 1);
});

test("a falsy answer still waits and times out with the message, no cause", async () => {
  await assert.rejects(
    until(() => Promise.resolve(null), { timeout: 20, interval: 2, message: "never true", log: () => undefined }),
    (error) => error.message === "never true" && error.cause === undefined,
  );
});
