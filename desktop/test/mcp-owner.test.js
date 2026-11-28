import assert from "node:assert/strict";
import { existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { spawn } from "node:child_process";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { createMcpOwner, generationProfile, hzConfigFolder, processIdentity, stopLeftover } from "../src/mcp-owner.js";
import { sourceOf } from "./main-source.js";

function folder(t) {
  const root = mkdtempSync(join(tmpdir(), "hzd-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  return root;
}

function fakes() {
  const events = [];
  const made = [];
  class Runtime {
    constructor(options) {
      made.push(options);
      Runtime.lastOptions = options;
      this.quits = 0;
      Runtime.last = this;
    }
    async quit() {
      events.push("runtime.quit");
      if (Runtime.blockedTimes > 0) {
        Runtime.blockedTimes -= 1;
        return { state: "blocked", stop: { state: "unverified" } };
      }
      return Runtime.blocked
        ? { state: "blocked", stop: { state: "unverified" } }
        : { state: "owned-server-closed", stop: { state: "stopped" } };
    }
  }
  class Control {
    constructor(runtime, configFolder, options = {}) {
      this.configFolder = configFolder;
      this.runtime = runtime;
      this.onLost = options.onLost;
      Control.made = (Control.made ?? 0) + 1;
      Control.last = this;
    }
    async listen() {
      events.push("listen");
      if (Control.refuse) throw new Error("another owner");
    }
    async close() {
      events.push("control.close");
    }
  }
  const open = (root, choice) => {
    events.push(`open:${choice.name}`);
    return { id: "fictional", name: choice.name, channel: choice.channel, directory: join(root, "p") };
  };
  return { events, made, Runtime, Control, open };
}

test("hz's configuration folder is found as the CLI finds it", () => {
  const home = "/Users/fictional";
  const found = (env, platform = "darwin") => hzConfigFolder({ env, home, platform });
  assert.equal(found({ HZ_CONFIG_HOME: "/x/hz" }), "/x/hz");
  assert.equal(found({ HZ_CONFIG_HOME: "~/hzc" }), `${home}/hzc`);
  assert.equal(found({ HZ_CONFIG_HOME: "/x//hz/./a/" }), "/x/hz/a");
  assert.equal(found({ XDG_CONFIG_HOME: "/x/xdg" }), "/x/xdg/hz");
  assert.equal(found({ HZ_CONFIG_HOME: "", XDG_CONFIG_HOME: "~/xdg" }), `${home}/xdg/hz`);
  assert.equal(found({}), `${home}/Library/Application Support/hz`);
  assert.equal(found({}, "linux"), `${home}/.config/hz`);
  // The CLI refuses these too: the app would resolve them against wherever it happens to run.
  assert.equal(found({ HZ_CONFIG_HOME: "rel" }), null);
  assert.equal(found({ XDG_CONFIG_HOME: "rel" }), null);
  assert.equal(found({ HZ_CONFIG_HOME: "~root/x" }), null);
});

test("the app answers as the owner with its own CLI choice, once, and quits the server with it", async (t) => {
  const root = folder(t);
  const { events, made, Runtime, Control, open } = fakes();
  const executable = () => "/fictional/installed/hz";
  const owner = createMcpOwner({
    profileRoot: () => join(root, "profiles"),
    configFolder: join(root, "config"),
    executable,
    Runtime,
    Control,
    open,
  });
  assert.equal(await owner.start(), true);
  assert.equal(await owner.start(), true);
  assert.deepEqual(events, ["open:mcp", "listen"]);
  assert.equal(made.length, 1);
  assert.equal(made[0].executable, executable);
  assert.equal(Control.last.configFolder, join(root, "config"));
  assert.equal(lstatSync(join(root, "config")).mode & 0o777, 0o700);
  const quit = await owner.quit();
  assert.equal(quit.state, "owned-server-closed");
  assert.deepEqual(events.slice(2), ["control.close", "runtime.quit"]);
  assert.equal(await owner.start(), false, "no new start after quit");
});

test("another owner, an unsafe folder or a relative profile root leave the app without an owner", async (t) => {
  const root = folder(t);
  const { events, Runtime, Control, open } = fakes();
  Control.refuse = true;
  const refused = createMcpOwner({ profileRoot: join(root, "p"), configFolder: join(root, "c"), Runtime, Control, open });
  assert.equal(await refused.start(), false);
  assert.equal((await refused.quit()).state, "owned-server-closed");
  assert.deepEqual(events, ["open:mcp", "listen"]);
  Control.refuse = false;
  const relative = createMcpOwner({ profileRoot: "profiles", configFolder: join(root, "c"), Runtime, Control, open });
  assert.equal(await relative.start(), false);
});

test("a quit still blocked after its retries can be asked again and still starts nothing", async (t) => {
  const root = folder(t);
  const { events, Runtime, Control, open } = fakes();
  Runtime.blocked = true;
  const owner = createMcpOwner({
    profileRoot: join(root, "p"),
    configFolder: join(root, "c"),
    Runtime,
    Control,
    open,
    quitPauseMs: 1,
  });
  await owner.start();
  assert.equal((await owner.quit()).state, "blocked");
  Runtime.blocked = false;
  assert.equal((await owner.quit()).state, "owned-server-closed");
  assert.equal(await owner.start(), false);
  assert.equal(events.filter((event) => event === "runtime.quit").length, 4, "three tries, then one more");
});

test("the main process starts the owner when ready and quits it with the app; no window or preload reaches it", () => {
  assert.match(sourceOf("main-startup.js"), /void ctx\.mcpOwner\?\.start\(\);/);
  assert.match(sourceOf("main-quit.js"), /ctx\.mcpOwner\.quit\(\)/);
  for (const name of ["preload.cjs", "workspace-picker-preload.cjs", "workspace-remote-preload.cjs", "player-chrome-preload.cjs", "main-ipc.js", "lifecycle-ipc.js"])
    assert.doesNotMatch(sourceOf(name), /mcpOwner|mcp-owner|managed-mcp|McpControl|OwnedMcpRuntime/, name);
});

function sleeper(t, ...args) {
  const child = spawn(process.execPath, ["-e", "setInterval(() => {}, 1000)", ...args], { stdio: "ignore" });
  t.after(() => child.kill("SIGKILL"));
  return new Promise((resolve) => child.once("spawn", () => setTimeout(() => resolve(child), 200)));
}
async function until(check, ms = 2_000) {
  for (let waited = 0; waited < ms && !check(); waited += 10) await new Promise((resolve) => setTimeout(resolve, 10));
  assert.ok(check());
}
const exited = (child) => child.exitCode !== null || child.signalCode !== null;

async function deadPid() {
  const child = spawn(process.execPath, ["-e", ""], { stdio: "ignore" });
  await new Promise((resolve) => child.once("exit", resolve));
  return child.pid;
}

function generationFolders(t) {
  const real = folder(t);
  const link = join(folder(t), "link");
  symlinkSync(real, link);
  const base = join(link, "stable", "mcp"); // as the owner sees it: through a link
  const development = join(real, "stable", "mcp", "development");
  mkdirSync(development, { recursive: true });
  const directory = join(realpathSync(development), `mcp-${"a1".repeat(12)}`);
  mkdirSync(directory);
  return { real, base, development: realpathSync(development), directory };
}

test("a previous owner's leftover server is stopped only when its identity matches and its owner is gone", async (t) => {
  const { base, directory } = generationFolders(t);
  const args = ["system", "serve", "mcp", "--port", "4242", "--exit-with-stdin"];
  const leftover = await sleeper(t, ...args);
  const seen = await processIdentity(leftover.pid);
  assert.equal(seen.state, "running");
  assert.ok(seen.command.endsWith(" --exit-with-stdin"), seen.command);
  assert.equal(seen.ppid, process.pid);
  const gone = { pid: await deadPid(), started: "Mon Jan 1 00:00:00 2001" };
  const record = {
    version: 1,
    generation: "g",
    pid: leftover.pid,
    port: 4242,
    directory,
    started: seen.started,
    command: seen.command,
    owner: gone,
  };
  // Another process now holding the pid (another start time) is never signalled.
  assert.equal(await stopLeftover({ ...record, started: "Mon Jan  1 00:00:00 2001" }, { base }), "foreign");
  // Neither is a process that is not an owned server on the recorded port.
  assert.equal(await stopLeftover({ ...record, port: 4243 }, { base }), "foreign");
  // Nor a server whose owner still runs: that owner only lost its lock (this test process is the owner here).
  const alive = { pid: process.pid, started: (await processIdentity(process.pid)).started };
  assert.equal(await stopLeftover({ ...record, owner: alive }, { base }), "owner-alive");
  assert.equal(exited(leftover), false);
  assert.equal(await stopLeftover(record, { base, waitMs: 3_000 }), "stopped");
  await new Promise((resolve) => setTimeout(resolve, 100));
  assert.equal(exited(leftover), true);
  assert.equal(existsSync(directory), false, "its real, realpath'd profile goes with it");
  assert.equal(await stopLeftover(record, { base }), "gone");

  const plain = await sleeper(t, "system", "serve", "mcp", "--port", "4242");
  const plainSeen = await processIdentity(plain.pid);
  const plainRecord = { ...record, pid: plain.pid, started: plainSeen.started, command: plainSeen.command };
  assert.equal(await stopLeftover(plainRecord, { base }), "foreign", "not started by an owner");
});

test("a leftover's profile is removed only when it is exactly one of this owner's generation folders", async (t) => {
  const { real, base, development, directory } = generationFolders(t);
  const victim = join(real, "victim");
  mkdirSync(victim);
  const linked = join(development, `mcp-${"b2".repeat(12)}`);
  symlinkSync(victim, linked);
  const elsewhere = join(folder(t), `mcp-${"c3".repeat(12)}`);
  mkdirSync(elsewhere);
  const identity = async () => ({ state: "gone" }); // the server is gone: only the profile is in question
  const kept = [];
  for (const candidate of [
    join(development, "..", "..", "..", "victim"),
    `${development}/../development/mcp-${"a1".repeat(12)}`,
    linked,
    elsewhere,
    join(development, "not-a-generation"),
    join(base, "development", `mcp-${"a1".repeat(12)}`), // the unresolved spelling of a real one
  ]) {
    const events = [];
    const outcome = await stopLeftover({ pid: 2, directory: candidate, owner: { pid: 2, started: "" } }, {
      base,
      identity,
      log: (event) => events.push(event),
    });
    assert.equal(outcome, "gone");
    kept.push(events.map((event) => event.outcome).join());
  }
  assert.deepEqual(kept, ["kept", "kept", "kept", "kept", "kept", "kept"]);
  assert.ok(existsSync(victim) && existsSync(elsewhere) && existsSync(directory) && existsSync(linked));
  assert.equal(await stopLeftover({ pid: 2, directory, owner: { pid: 2, started: "" } }, { base, identity }), "gone");
  assert.equal(existsSync(directory), false);
  assert.equal(generationProfile(directory, base), false);
});

test("the owner records its server, and a new owner stops only an orphaned leftover", async (t) => {
  const root = folder(t);
  const config = join(root, "c");
  const { Runtime, Control, open } = fakes();
  let serverParent = 999;
  const server = { started: "then", command: "hz system serve mcp --port 9 --exit-with-stdin" };
  const identity = async (pid) =>
    pid === 4321
      ? { state: "running", ...server, ppid: serverParent }
      : pid === process.pid
        ? { state: "running", started: "me", command: "app", ppid: 1 }
        : { state: "gone" };
  const owner = createMcpOwner({ profileRoot: join(root, "p"), configFolder: config, Runtime, Control, open, identity });
  assert.equal(await owner.start(), true);
  mkdirSync(join(config, "mcp-owner"), { mode: 0o700 });
  const record = Runtime.lastOptions.record;
  record({ generation: "g", pid: 4321, port: 9, directory: join(root, "p", "x") });
  const file = join(config, "mcp-owner", "running.json");
  await until(() => existsSync(file));
  assert.equal(lstatSync(file).mode & 0o777, 0o600);
  const saved = JSON.parse(readFileSync(file, "utf8"));
  assert.deepEqual(Object.keys(saved).sort(), ["command", "directory", "generation", "owner", "pid", "port", "started", "version"]);
  assert.deepEqual(saved.owner, { pid: process.pid, started: "me" });
  assert.doesNotMatch(JSON.stringify(saved), /hzmcp_|token/);
  await owner.quit();

  const kills = [];
  let alive = true;
  const next = () =>
    createMcpOwner({
      profileRoot: join(root, "p"),
      configFolder: config,
      Runtime,
      Control,
      open,
      identity: async (pid) => (!alive && pid === 4321 ? { state: "gone" } : identity(pid)),
      kill: (pid, signal) => {
        kills.push([pid, signal]);
        alive = false;
      },
    });
  // The recorded owner (this process) is alive and the server is still its child: a live owner whose lock helper
  // died. Nothing is signalled and the record stays.
  const second = next();
  assert.equal(await second.start(), true);
  assert.deepEqual(kills, []);
  const leftover = join(config, "mcp-owner", "leftover.json");
  assert.equal(existsSync(leftover), true, "set aside, so this owner's own record cannot replace it");
  await second.quit();
  // Once the server is an orphan its owner is gone: the next owner stops it before it answers.
  serverParent = 1;
  const third = next();
  assert.equal(await third.start(), true);
  assert.deepEqual(kills, [[4321, "SIGINT"]]);
  assert.equal(existsSync(leftover), false);
  assert.equal(existsSync(file), false);
  await third.quit();
});

test("a blocked quit is asked again before the app goes", async (t) => {
  const root = folder(t);
  const { events, Runtime, Control, open } = fakes();
  Runtime.blockedTimes = 2;
  const owner = createMcpOwner({ profileRoot: join(root, "p"), configFolder: join(root, "c"), Runtime, Control, open, quitPauseMs: 1 });
  await owner.start();
  assert.equal((await owner.quit()).state, "owned-server-closed");
  assert.deepEqual(events.filter((event) => event === "runtime.quit"), ["runtime.quit", "runtime.quit", "runtime.quit"]);
});

test("after a lost lock the owner listens again with the same server", async (t) => {
  const root = folder(t);
  const { events, Runtime, Control, open } = fakes();
  const owner = createMcpOwner({ profileRoot: join(root, "p"), configFolder: join(root, "c"), Runtime, Control, open, relistenMs: 1 });
  await owner.start();
  const first = Control.last;
  first.onLost();
  for (let waited = 0; Control.last === first && waited < 1000; waited += 10) await new Promise((r) => setTimeout(r, 10));
  assert.notEqual(Control.last, first);
  assert.equal(Control.last.runtime, first.runtime, "the running server keeps its runtime");
  assert.deepEqual(events.filter((event) => event === "listen").length, 2);
  await owner.quit();
});

test("one ps call reads pid, parent, start and command; only a confirmed missing pid is gone", async () => {
  const answer = (stdout, error = null) => async () => ({ stdout, error });
  const running = await processIdentity(4321, {
    run: answer(" 4321     1 Sat Nov  8 20:17:01 2026     /usr/bin/python3 /x/hz system serve mcp --port 9 --exit-with-stdin\n"),
  });
  assert.deepEqual(running, {
    state: "running",
    pid: 4321,
    ppid: 1,
    started: "Sat Nov 8 20:17:01 2026",
    command: "/usr/bin/python3 /x/hz system serve mcp --port 9 --exit-with-stdin",
  });
  const calls = [];
  await processIdentity(7, { run: async (args) => (calls.push(args), { stdout: "", error: { code: 1 } }), alive: () => false });
  assert.deepEqual(calls, [["-ww", "-o", "pid=,ppid=,lstart=,command=", "-p", "7"]], "one call, every field");
  const missing = { code: 1 };
  assert.deepEqual(await processIdentity(7, { run: answer("", missing), alive: () => false }), { state: "gone" });
  // ps found nothing but the kernel still has the pid, ps timed out, could not run, or said something else: unknown.
  assert.deepEqual(await processIdentity(7, { run: answer("", missing), alive: () => true }), { state: "unknown" });
  const timedOut = { code: null, killed: true, signal: "SIGTERM" };
  assert.deepEqual(await processIdentity(7, { run: answer("", timedOut), alive: () => false }), { state: "unknown" });
  assert.deepEqual(await processIdentity(7, { run: answer("", { code: "ENOENT" }), alive: () => false }), { state: "unknown" });
  assert.deepEqual(await processIdentity(7, { run: answer("garbage\n") }), { state: "unknown" });
  assert.deepEqual(await processIdentity(7, { run: answer(" 8 1 Sat Nov 28 20:17:01 2026 x\n") }), { state: "unknown" });
  // The real ps: this process runs, a finished one is gone.
  assert.equal((await processIdentity(process.pid)).state, "running");
  assert.deepEqual(await processIdentity(await deadPid()), { state: "gone" });
});

test("a leftover ps cannot judge keeps its record and profile, and is tried again", async (t) => {
  const { base, directory } = generationFolders(t);
  const record = {
    version: 1,
    generation: "g",
    pid: 4321,
    port: 9,
    directory,
    started: "then",
    command: "hz system serve mcp --port 9 --exit-with-stdin",
    owner: { pid: 4320, started: "before" },
  };
  const kills = [];
  const unknown = async () => ({ state: "unknown" });
  assert.equal(await stopLeftover(record, { base, identity: unknown, kill: (...args) => kills.push(args) }), "unknown");
  assert.deepEqual(kills, []);
  assert.equal(existsSync(directory), true, "an unknown server keeps its profile");
  // The server is known, but its owner is not: still nothing is signalled.
  const ownerUnknown = async (pid) =>
    pid === 4321 ? { state: "running", ppid: 999, started: "then", command: record.command } : { state: "unknown" };
  assert.equal(await stopLeftover(record, { base, identity: ownerUnknown, kill: (...args) => kills.push(args) }), "unknown");
  assert.deepEqual(kills, []);

  const root = folder(t);
  const config = join(root, "c");
  mkdirSync(join(config, "mcp-owner"), { recursive: true, mode: 0o700 });
  const file = join(config, "mcp-owner", "running.json");
  writeFileSync(file, `${JSON.stringify(record)}\n`, { mode: 0o600 });
  const { Runtime, Control } = fakes();
  const open = (_root, choice) => ({ id: "fictional", ...choice, directory: base });
  let psWorks = false;
  const events = [];
  const owner = createMcpOwner({
    profileRoot: join(root, "p"),
    configFolder: config,
    Runtime,
    Control,
    open,
    identity: async () => (psWorks ? { state: "gone" } : { state: "unknown" }),
    log: (event) => events.push(event),
    leftoverRetryMs: 20,
  });
  t.after(() => owner.quit());
  assert.equal(await owner.start(), true);
  const leftover = join(config, "mcp-owner", "leftover.json");
  assert.equal(existsSync(leftover), true, "kept, and set aside from this owner's own record");
  assert.equal(existsSync(directory), true);
  psWorks = true;
  await until(() => !existsSync(leftover));
  assert.equal(existsSync(directory), false, "removed once ps confirms the server is gone");
  assert.deepEqual(
    events.filter((event) => event.event === "mcp.owner.leftover").map((event) => event.outcome).slice(-1),
    ["gone"],
  );
});

test("record writes run in order: a quick start and stop leave no record", async (t) => {
  const root = folder(t);
  const config = join(root, "c");
  const { Runtime, Control, open } = fakes();
  let release;
  const slow = new Promise((resolve) => {
    release = resolve;
  });
  const identity = async () => {
    await slow;
    return { state: "running", ppid: 1, started: "then", command: "c" };
  };
  const owner = createMcpOwner({ profileRoot: join(root, "p"), configFolder: config, Runtime, Control, open, identity });
  t.after(() => owner.quit());
  await owner.start();
  mkdirSync(join(config, "mcp-owner"), { mode: 0o700 });
  Runtime.lastOptions.record({ generation: "g", pid: 4321, port: 9, directory: join(root, "x") });
  Runtime.lastOptions.record(null);
  release();
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.equal(existsSync(join(config, "mcp-owner", "running.json")), false);
});
