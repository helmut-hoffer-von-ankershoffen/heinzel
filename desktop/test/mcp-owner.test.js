import assert from "node:assert/strict";
import { existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { spawn } from "node:child_process";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { createMcpOwner, hzConfigFolder, processIdentity, stopLeftover } from "../src/mcp-owner.js";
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
const exited = (child) => child.exitCode !== null || child.signalCode !== null;

test("a previous owner's leftover server is stopped only when its start time and command still match", async (t) => {
  const root = folder(t);
  const args = ["system", "serve", "mcp", "--port", "4242", "--exit-with-stdin"];
  const leftover = await sleeper(t, ...args);
  const seen = processIdentity(leftover.pid);
  assert.ok(seen?.command.endsWith(" --exit-with-stdin"), seen?.command);
  const directory = join(root, "development", "mcp-leftover");
  mkdirSync(directory, { recursive: true });
  const record = { version: 1, generation: "g", pid: leftover.pid, port: 4242, directory, ...seen };
  // Another process now holding the pid (another start time) is never signalled.
  assert.equal(await stopLeftover({ ...record, started: "Mon Jan  1 00:00:00 2001" }, { profileRoot: root }), "foreign");
  // Neither is a process that is not an owned server on the recorded port.
  assert.equal(await stopLeftover({ ...record, port: 4243 }, { profileRoot: root }), "foreign");
  assert.equal(exited(leftover), false);
  assert.equal(await stopLeftover(record, { profileRoot: root, waitMs: 3_000 }), "stopped");
  await new Promise((resolve) => setTimeout(resolve, 100));
  assert.equal(exited(leftover), true);
  assert.equal(existsSync(directory), false, "its profile goes with it");
  assert.equal(await stopLeftover(record, { profileRoot: root }), "gone");

  const plain = await sleeper(t, "system", "serve", "mcp", "--port", "4242");
  const plainRecord = { ...record, pid: plain.pid, ...processIdentity(plain.pid) };
  assert.equal(await stopLeftover(plainRecord, { profileRoot: root }), "foreign", "not started by an owner");
});

test("the owner records its server, and a new owner stops what a previous one left", async (t) => {
  const root = folder(t);
  const config = join(root, "c");
  const { Runtime, Control, open } = fakes();
  const identity = (pid) => (pid === 4321 ? { started: "then", command: "hz system serve mcp --port 9 --exit-with-stdin" } : null);
  const owner = createMcpOwner({ profileRoot: join(root, "p"), configFolder: config, Runtime, Control, open, identity });
  assert.equal(await owner.start(), true);
  mkdirSync(join(config, "mcp-owner"), { mode: 0o700 });
  const record = Runtime.lastOptions.record;
  record({ generation: "g", pid: 4321, port: 9, directory: join(root, "p", "x") });
  const file = join(config, "mcp-owner", "running.json");
  assert.equal(lstatSync(file).mode & 0o777, 0o600);
  const saved = JSON.parse(readFileSync(file, "utf8"));
  assert.deepEqual(Object.keys(saved).sort(), ["command", "directory", "generation", "pid", "port", "started", "version"]);
  assert.doesNotMatch(JSON.stringify(saved), /hzmcp_|token/);
  await owner.quit();

  // The app died with that record in place: the next owner stops the matching process before it answers.
  const kills = [];
  let alive = true;
  const next = createMcpOwner({
    profileRoot: join(root, "p"),
    configFolder: config,
    Runtime,
    Control,
    open,
    identity: (pid) => (alive ? identity(pid) : null),
    kill: (pid, signal) => {
      kills.push([pid, signal]);
      alive = false;
    },
  });
  assert.equal(await next.start(), true);
  assert.deepEqual(kills, [[4321, "SIGINT"]]);
  assert.equal(existsSync(file), false);
  record(null);
  await next.quit();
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
