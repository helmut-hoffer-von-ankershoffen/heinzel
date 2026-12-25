import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync, rmSync, chmodSync, symlinkSync, linkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { EventEmitter } from "node:events";
import { PassThrough } from "node:stream";
import test from "node:test";
import { ATTACH_ARGUMENTS, acquireDesktopGate, attachReason, createOwnedCli, developmentCli, installedCli } from "../src/owned-cli.js";

const url = "http://127.0.0.1:43817/#token=abcdefghijklmnopqrstuvwxyz0123456789";

function makeChild() {
  const child = new EventEmitter();
  child.stdout = new PassThrough();
  child.stderr = new PassThrough();
  child.stdin = new PassThrough();
  child.received = "";
  child.stdin.on("data", (chunk) => { child.received += chunk.toString("utf8"); });
  child.exitCode = null;
  child.signalCode = null;
  child.kills = [];
  child.kill = (signal) => { child.kills.push(signal); return true; };
  child.finish = (output, code = 0, signal = null) => {
    if (output) child.stdout.write(output);
    child.exitCode = code;
    child.signalCode = signal;
    setImmediate(() => child.emit("close", code, signal));
  };
  return child;
}

test("attaches with the fixed attach arguments and never spawns `ui serve`", async () => {
  const child = makeChild();
  let spawned;
  const owned = createOwnedCli({ spawn: (...args) => { spawned = args; return child; } });
  const started = owned.start();
  assert.deepEqual(spawned, ["hz", ["ui", "attach", "--bridge-token-stdin"], {
    shell: false,
    windowsHide: true,
    stdio: ["pipe", "pipe", "pipe"],
  }]);
  assert.deepEqual([...ATTACH_ARGUMENTS], spawned[1]);
  assert.equal(spawned[1].includes("serve"), false);
  assert.equal(spawned[1].includes("--port"), false);
  child.finish(`${url}\n`);
  const connection = await started;
  assert.equal(connection.origin, "http://127.0.0.1:43817");
  assert.equal(connection.token, "abcdefghijklmnopqrstuvwxyz0123456789");
  assert.equal(owned.currentConnection(), connection);
  assert.equal(JSON.stringify(connection).includes(url), false);
  assert.equal(owned.isRunning(), true);
});

test("the bridge token goes to attach on stdin only, never in arguments or this process's environment", async () => {
  const child = makeChild();
  let spawned;
  const token = "b".repeat(43);
  const taken = [];
  const bridge = { offer: () => `${token}\nproven\n`, registered: (value) => taken.push(value) };
  const owned = createOwnedCli({ spawn: (...args) => { spawned = args; return child; }, bridge, env: { HZ_CALLER: "desktop-app" } });
  const started = owned.start();
  child.finish(`${url}\n`);
  await started;
  assert.equal(child.received, `${token}\nproven\n`);
  assert.deepEqual(taken, [true]);
  assert.equal(spawned[1].join(" ").includes(token), false);
  assert.equal(Object.values(spawned[2].env).includes(token), false);
  assert.equal(spawned[2].env.HZ_CALLER, "desktop-app");
  assert.equal(process.env.HZ_CALLER, undefined);
});

test("one attach per handle: a second start reuses it and spawns nothing", async () => {
  const child = makeChild();
  let spawns = 0;
  const owned = createOwnedCli({ spawn: () => { spawns += 1; return child; } });
  const first = owned.start();
  child.finish(`${url}\n`);
  assert.equal(await owned.start(), await first);
  assert.equal(spawns, 1);
});

test("a failed attach rejects with one reason, exposes no credential and never falls back to serving", async (t) => {
  for (const [name, output, code] of [
    ["nonzero exit", `${url}\n`, 1],
    ["no line", "", 0],
    ["two lines", `${url}\nmore\n`, 0],
    ["unfinished line", url, 0],
    ["oversized", "x".repeat(4097), 0],
    ["not a link", "x\n", 0],
  ]) {
    await t.test(name, async () => {
      const child = makeChild();
      const spawned = [];
      const owned = createOwnedCli({ spawn: (_command, args) => { spawned.push(args); return child; } });
      const started = owned.start();
      child.finish(output, code);
      await assert.rejects(started, (error) => !error.message.includes("abcdefghijklmnopqrstuvwxyz"));
      assert.deepEqual(spawned, [[...ATTACH_ARGUMENTS]]);
      assert.equal(owned.isRunning(), false);
      assert.deepEqual(await owned.exited(), { code: null, signal: null, failedToStart: true });
      assert.deepEqual(await owned.stop(), { outcome: "not-started", code: null, signal: null, processError: false });
    });
  }
});

test("a failed attach names the reason attach wrote to stderr, without paths, links or tokens (zeqvc)", async () => {
  const child = makeChild();
  const owned = createOwnedCli({ spawn: () => child });
  const started = owned.start();
  child.stderr.write("Retired 1 old server\n");
  child.stderr.write(`Can't attach: the service at /Users/someone/.local/state/heinzel/web did not answer ${url}\n\n`);
  child.finish("", 1);
  await assert.rejects(started, (error) => {
    assert.match(error.message, /^Heinzelmännchen could not reach its local service: Can't attach: the service at …/);
    assert.equal(error.message.includes("/Users/"), false);
    assert.equal(error.message.includes("abcdefghijklmnopqrstuvwxyz"), false);
    assert.equal(error.message.includes("http://"), false);
    return true;
  });
});

test("attach stderr is drained and bounded: a flood neither blocks nor grows the reason", async () => {
  const child = makeChild();
  const owned = createOwnedCli({ spawn: () => child });
  const started = owned.start();
  child.stderr.write(`Can't attach: ${"x".repeat(20_000)}\n`);
  child.finish("", 1);
  await assert.rejects(started, (error) => error.message.length <= 260);
});

test("a successful attach ignores what it wrote to stderr", async () => {
  const child = makeChild();
  const owned = createOwnedCli({ spawn: () => child });
  const started = owned.start();
  child.stderr.write("Stopped 1 old server\n");
  child.finish(`${url}\n`);
  assert.equal((await started).origin, "http://127.0.0.1:43817");
});

// `BRIDGE_REFUSED` in src/heinzel/modules/system/lifecycle/_web_support.py, as `hz ui attach` prints it (ei58y).
const KEPT_BRIDGE = "Another program holds the browser bridge, so the built-in browser is off.";

test("a browser bridge another program holds still opens the app, with one short whole line (ei58y)", async () => {
  const child = makeChild();
  const taken = [];
  const owned = createOwnedCli({ spawn: () => child, bridge: { offer: () => "b\n", registered: (value) => taken.push(value) } });
  const started = owned.start();
  child.stderr.write(`${KEPT_BRIDGE}\n`);
  child.finish(`${url}\n`);
  const connection = await started;
  assert.equal(connection.origin, "http://127.0.0.1:43817");
  assert.equal(owned.isRunning(), true);
  assert.deepEqual(taken, [false], "the bridge learns that this attach's token is worth nothing");
  // The line is whole as the app renders an attach reason: under 80 columns, so no pipe wraps it into "again.".
  assert.ok(KEPT_BRIDGE.length < 80);
  assert.equal(attachReason(`${KEPT_BRIDGE}\n`), KEPT_BRIDGE);
});

test("a slow attach times out and only the attach command gets SIGINT", async () => {
  const child = makeChild();
  const owned = createOwnedCli({ spawn: () => child, startupTimeoutMs: 5 });
  await assert.rejects(owned.start(), /took too long/);
  assert.deepEqual(child.kills, ["SIGINT"]);
});

test("a spawn error rejects", async () => {
  const child = makeChild();
  const owned = createOwnedCli({ spawn: () => child });
  const started = owned.start();
  child.emit("error", new Error("spawn failed"));
  await assert.rejects(started);
  await assert.rejects(createOwnedCli({ spawn: () => { throw new Error("no"); } }).start());
});

test("quitting detaches and signals nothing: the owned service is not the app's to stop", async () => {
  const child = makeChild();
  const owned = createOwnedCli({ spawn: () => child });
  assert.deepEqual(await owned.stop(), { outcome: "not-started", code: null, signal: null, processError: false });
  const started = owned.start();
  child.finish(`${url}\n`);
  await started;
  assert.deepEqual(await owned.stop(), { outcome: "detached", code: null, signal: null, processError: false });
  assert.deepEqual(child.kills, []);
  assert.equal(owned.isRunning(), false);
});

test("installed binding selects only a configured absolute executable", (t) => {
  const home = mkdtempSync(join(tmpdir(), "hz-binding-"));
  t.after(() => rmSync(home, { recursive: true, force: true }));
  const directory = join(home, ".config", "heinzel");
  mkdirSync(directory, { recursive: true });
  const receipt = join(directory, "desktop-owned-cli.json");
  const executable = join(home, "hz");
  writeFileSync(executable, "#!/bin/sh\n", { mode: 0o700 });
  const bind = (value) => writeFileSync(receipt, JSON.stringify(value), { mode: 0o600 });
  assert.throws(() => installedCli(home), /could not find/);
  bind({ version: 1, executable });
  assert.equal(installedCli(home), executable);
  for (const value of [
    { version: 1, executable: "hz" }, { version: 2, executable },
    { version: 1, executable, extra: true }, { version: 1, executable: home },
    { version: 1, executable: join(home, "missing") },
  ]) {
    bind(value);
    assert.throws(() => installedCli(home), /could not find/);
  }
  bind({ version: 1, executable });
  chmodSync(receipt, 0o644);
  assert.throws(() => installedCli(home), /could not find/);
  chmodSync(receipt, 0o600);
  const secondLink = join(home, "other-receipt");
  linkSync(receipt, secondLink);
  assert.throws(() => installedCli(home), /could not find/);
  rmSync(secondLink);
  chmodSync(directory, 0o777);
  assert.throws(() => installedCli(home), /could not find/);
  chmodSync(directory, 0o700);
  assert.equal(installedCli(home), executable);
  chmodSync(executable, 0o600);
  assert.throws(() => installedCli(home), /could not find/);
  rmSync(receipt);
  symlinkSync(executable, receipt);
  assert.throws(() => installedCli(home), /could not find/);
});

test("a usage error from hz fails the start like any other failed attach", async () => {
  const child = makeChild();
  const owned = createOwnedCli({ spawn: () => child });
  const started = owned.start();
  child.finish("", 2);
  await assert.rejects(started, error => !/too old/.test(error.message));
});

test("a service that stops answering (a crash restart: new token, bridge forgotten) settles exited for a re-attach", async () => {
  const child = makeChild();
  let tick;
  let cleared = 0;
  let answering = true;
  const probed = [];
  const owned = createOwnedCli({
    spawn: () => child,
    probe: async (connection) => { probed.push(connection.origin); if (!answering) throw Object.assign(new Error("401"), { status: 401 }); },
    setInterval: (callback) => { tick = callback; return 7; },
    clearInterval: (id) => { assert.equal(id, 7); cleared += 1; },
  });
  const started = owned.start();
  child.finish(`${url}\n`);
  await started;
  await tick();
  assert.equal(owned.isRunning(), true);
  answering = false;
  await tick();
  await tick();
  assert.equal(owned.isRunning(), true, "two failed probes are not yet a loss");
  await tick();
  assert.equal(owned.isRunning(), false, "the third consecutive failure is");
  assert.deepEqual(await owned.exited(), { code: null, signal: null, serviceLost: true });
  assert.equal(cleared, 1);
  assert.equal(probed.length, 4);
  // The next attach is a new handle, so it registers the bridge token again with the new server.
  const next = makeChild();
  const again = createOwnedCli({ spawn: () => next, bridge: { offer: () => `${"c".repeat(43)}\n`, registered: () => {} } });
  const reattached = again.start();
  next.finish(`${url}\n`);
  await reattached;
  assert.equal(next.received, `${"c".repeat(43)}\n`);
});

test("a probe that fails and then answers again resets the count: a restart blip is no loss", async () => {
  const child = makeChild();
  let tick;
  const answers = [false, false, true, false, false, true];
  const owned = createOwnedCli({
    spawn: () => child,
    probe: async () => { if (!answers.shift()) throw new Error("refused"); },
    setInterval: (callback) => { tick = callback; return 1; },
    clearInterval: () => assert.fail("never lost"),
  });
  const started = owned.start();
  child.finish(`${url}\n`);
  await started;
  for (let i = 0; i < 6; i++) await tick();
  assert.equal(owned.isRunning(), true);
});

// What `renew` needs: a service whose process the test chooses, and each `hz ui attach` as a child of its own.
async function renewable({ probeIntervalMs = 0 } = {}) {
  const children = [], taken = [];
  const service = { instance: "before", answers: true, asked: 0 };
  const bridge = { offer: () => `${children.length}\nproven\n`, registered: (value) => taken.push(value) };
  const owned = createOwnedCli({ bridge, spawn: () => { children.push(makeChild()); return children.at(-1); }, setInterval: () => 1, clearInterval: () => {},
    probeIntervalMs, probe: async () => { service.asked += 1; if (!service.answers) throw new Error("refused"); return { instance: service.instance }; } });
  const started = owned.start();
  children[0].finish(`${url}\n`);
  await started;
  const settle = () => new Promise((resolve) => setImmediate(resolve));
  const renew = async (code = 0, line = "") => {
    const before = children.length;
    const done = owned.renew();
    await settle();
    if (children.length > before) {
      children.at(-1).stderr.write(line);
      children.at(-1).finish(code ? "" : `${url}\n`, code);
    }
    await done;
    return children.length - before;
  };
  return { owned, service, children, taken, renew, settle };
}

test("an app hz doesn't know attaches again once for each process of the service, and keeps its connection", async () => {
  const f = await renewable();
  const connection = f.owned.currentConnection();
  assert.equal(await f.renew(0, `${KEPT_BRIDGE}\n`), 1);
  assert.equal(await f.renew(), 0, "the same process says the same");
  f.service.answers = false;
  assert.equal(await f.renew(), 0, "nobody answers while hz restarts");
  Object.assign(f.service, { answers: true, instance: "after" });
  assert.equal(await f.renew(), 1);
  assert.equal(await f.renew(), 0);
  assert.deepEqual(f.taken, [true, false, true]);
  assert.equal(f.children[2].received, "3\nproven\n", "with a token of its own, and the mark");
  assert.equal(f.owned.currentConnection(), connection);
  assert.equal(f.owned.isRunning(), true);
});

test("an attach that fails for the bridge alone is tried again, but not for ever, and is no lost service", async () => {
  const f = await renewable();
  const tried = [];
  for (let i = 0; i < 5; i++) tried.push(await f.renew(1));
  assert.deepEqual(tried, [1, 1, 1, 0, 0]);
  assert.equal(f.owned.isRunning(), true);
  assert.equal(f.owned.exitResult(), null);
  f.service.instance = "after";
  assert.equal(await f.renew(1), 1);
  assert.equal(await f.renew(), 1);
  assert.equal(await f.renew(), 0);
});

test("whatever answers on hz's port, the app attaches six times a minute at most", async (t) => {
  t.mock.timers.enable({ apis: ["Date"] });
  const f = await renewable();
  const another = async () => { f.service.instance += "+"; return f.renew(); };
  let attached = 0;
  for (let i = 0; i < 20; i++) attached += await another();
  assert.equal(attached, 6);
  t.mock.timers.tick(59_999);
  assert.equal(await another(), 0);
  t.mock.timers.tick(1);
  assert.equal(await f.renew(), 1, "the process it had no room for is still new to it");
});

test("a service attached to a moment ago is not asked again, so the first page waits for one verification", async (t) => {
  t.mock.timers.enable({ apis: ["Date"] });
  const f = await renewable({ probeIntervalMs: 5_000 });
  t.mock.timers.tick(4_999);
  assert.equal(await f.renew(), 0);
  assert.equal(f.service.asked, 0);
  t.mock.timers.tick(1);
  assert.equal(await f.renew(), 1);
  f.service.instance = "after";
  assert.equal(await f.renew(), 0, "nor right after attaching again");
  t.mock.timers.tick(5_000);
  assert.equal(await f.renew(), 1);
});

test("one attach at a time, and none before the first or after quitting", async () => {
  const none = createOwnedCli({ spawn: () => assert.fail("not attached yet"), probe: async () => ({ instance: "before" }) });
  await none.renew();
  const f = await renewable();
  const first = f.owned.renew();
  await f.owned.renew();
  await f.settle();
  assert.equal(f.children.length, 2);
  f.children[1].finish(`${url}\n`);
  await first;
  await f.owned.stop();
  f.service.instance = "after";
  assert.equal(await f.renew(), 0);
});

test("a background window skips probes and a failed probe for an old epoch cannot detach", async () => {
  const child = makeChild();
  let tick;
  let context = null;
  let rejectProbe;
  const owned = createOwnedCli({
    spawn: () => child,
    probe: () => new Promise((_, reject) => { rejectProbe = reject; }),
    probeContext: () => context,
    lostAfter: 1,
    setInterval: (callback) => { tick = callback; return 1; },
    clearInterval: () => {},
  });
  const started = owned.start();
  child.finish(`${url}\n`);
  await started;
  await tick();
  assert.equal(rejectProbe, undefined);
  context = 1;
  const stale = tick();
  context = 2;
  rejectProbe(new Error("old connection failed"));
  await stale;
  assert.equal(owned.isRunning(), true);

  const current = tick();
  rejectProbe(new Error("current connection failed"));
  await current;
  assert.deepEqual(await owned.exited(), { code: null, signal: null, serviceLost: true });
});

test("a dev run takes only an absolute HZ_DESKTOP_DEV_CLI, else hz on PATH", () => {
  assert.equal(developmentCli({}), "hz");
  assert.equal(developmentCli({ HZ_DESKTOP_DEV_CLI: "/tmp/isolated/hz" }), "/tmp/isolated/hz");
  assert.equal(developmentCli({ HZ_DESKTOP_DEV_CLI: "relative/hz" }), "hz");
});

test("quitting stops the probe", async () => {
  const child = makeChild();
  let cleared = 0;
  const owned = createOwnedCli({ spawn: () => child, probe: async () => {}, setInterval: () => 9, clearInterval: () => { cleared += 1; } });
  const started = owned.start();
  child.finish(`${url}\n`);
  await started;
  await owned.stop();
  assert.equal(cleared, 1);
});

test("uses the resolved executable without shell lookup", async () => {
  const child = makeChild();
  let command;
  const owned = createOwnedCli({ executable: () => "/owned/hz", spawn: (value) => { command = value; return child; } });
  const started = owned.start();
  child.finish(`${url}\n`);
  await started;
  assert.equal(command, "/owned/hz");
  await owned.stop();
});

test("desktop gate holds the installer lock and refuses a pending journal", { skip: process.platform !== "darwin" }, async (t) => {
  const home = mkdtempSync(join(tmpdir(), "hz-gate-"));
  t.after(() => rmSync(home, { recursive: true, force: true }));
  const directory = join(home, ".config", "heinzel");
  mkdirSync(directory, { recursive: true });
  const lock = join(directory, "desktop-use.lock");
  writeFileSync(lock, "", { mode: 0o600 });
  const gate = await acquireDesktopGate(home);
  const { spawnSync } = await import("node:child_process");
  const probe = () => spawnSync("/usr/bin/python3", ["-c", "import fcntl,sys; f=open(sys.argv[1]); fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)", lock]);
  assert.notEqual(probe().status, 0);
  await assert.rejects(acquireDesktopGate(home), /could not secure/);
  const closed = new Promise((resolve) => gate.once("close", resolve));
  gate.stdin.end();
  await closed;
  assert.equal(probe().status, 0);
  chmodSync(lock, 0o644);
  await assert.rejects(acquireDesktopGate(home), /could not secure/);
  chmodSync(lock, 0o600);
  writeFileSync(join(directory, "desktop-installation-journal.json"), "{}", { mode: 0o600 });
  await assert.rejects(acquireDesktopGate(home), /could not secure/);
});
