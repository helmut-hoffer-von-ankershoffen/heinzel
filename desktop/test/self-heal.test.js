import assert from "node:assert/strict";
import test from "node:test";
import { FIRST_DELAY_MS, HEAL_ARGUMENTS, INTERVAL_MS, createSelfHeal } from "../src/self-heal.js";

function clock() {
  const timers = [];
  return {
    timers,
    setTimer: (fn, delay) => { const timer = { fn, delay, cleared: false }; timers.push(timer); return timer; },
    clearTimer: (timer) => { timer.cleared = true; },
    async fire() {
      const timer = timers.shift();
      assert.ok(timer && !timer.cleared);
      timer.fn();
      await new Promise((resolve) => setImmediate(resolve));
      return timer;
    },
  };
}

function child(outcome = "healthy") {
  const calls = [];
  const execFile = (command, args, options, done) => {
    calls.push({ command, args, options });
    setImmediate(() => done(null, JSON.stringify({ outcome }), ""));
  };
  return { calls, execFile };
}

test("it runs the installed hz's heal after start and then every five minutes", async () => {
  const time = clock();
  const run = child();
  const heal = createSelfHeal({ executable: () => "/tool/bin/hz", execFile: run.execFile, ...time });
  heal.start();
  assert.equal(time.timers[0].delay, FIRST_DELAY_MS);
  await time.fire();
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(run.calls.map((call) => [call.command, call.args]), [["/tool/bin/hz", [...HEAL_ARGUMENTS]]]);
  assert.equal(run.calls[0].options.shell, false);
  assert.equal(run.calls[0].options.env.HZ_UPDATE_CHECK, "false");
  assert.equal(run.calls[0].options.env.PYTHONDONTWRITEBYTECODE, "1");
  assert.equal(time.timers[0].delay, INTERVAL_MS);
  await time.fire();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(run.calls.length, 2);
  heal.stop();
  assert.equal(time.timers[0].cleared, true);
});

test("a run never overlaps the one before it and reports the outcome", async () => {
  let finish;
  const calls = [];
  const heal = createSelfHeal({
    executable: () => "/tool/bin/hz",
    execFile: (command, args, options, done) => { calls.push(command); finish = done; },
  });
  const first = heal.once();
  assert.equal(await heal.once(), null);
  assert.equal(calls.length, 1);
  assert.equal(heal.running, true);
  finish(null, JSON.stringify({ outcome: "repaired" }), "");
  assert.equal(await first, "repaired");
  assert.equal(heal.running, false);
});

test("no installed hz, a failing child or unreadable output change nothing", async () => {
  const missing = createSelfHeal({ executable: () => { throw new Error("not installed"); } });
  assert.equal(await missing.once(), null);
  const failing = createSelfHeal({
    executable: () => "/tool/bin/hz",
    execFile: (command, args, options, done) => done(Object.assign(new Error("x"), { code: 1 }), "not json", ""),
  });
  assert.equal(await failing.once(), null);
  const throwing = createSelfHeal({ executable: () => "/tool/bin/hz", execFile: () => { throw new Error("spawn"); } });
  assert.equal(await throwing.once(), null);
  assert.equal(throwing.running, false);
});

test("stopping before the first run schedules nothing more, and start is idempotent", () => {
  const time = clock();
  const heal = createSelfHeal({ executable: () => "/tool/bin/hz", execFile: child().execFile, ...time });
  heal.start();
  heal.start();
  assert.equal(time.timers.length, 1);
  heal.stop();
  assert.equal(time.timers[0].cleared, true);
});
