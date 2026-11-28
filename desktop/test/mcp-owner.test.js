import assert from "node:assert/strict";
import { lstatSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { createMcpOwner, hzConfigFolder } from "../src/mcp-owner.js";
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
      this.quits = 0;
      Runtime.last = this;
    }
    async quit() {
      events.push("runtime.quit");
      return Runtime.blocked
        ? { state: "blocked", stop: { state: "unverified" } }
        : { state: "owned-server-closed", stop: { state: "stopped" } };
    }
  }
  class Control {
    constructor(runtime, configFolder) {
      this.configFolder = configFolder;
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

test("a blocked quit can be asked again and still starts nothing", async (t) => {
  const root = folder(t);
  const { events, Runtime, Control, open } = fakes();
  Runtime.blocked = true;
  const owner = createMcpOwner({ profileRoot: join(root, "p"), configFolder: join(root, "c"), Runtime, Control, open });
  await owner.start();
  assert.equal((await owner.quit()).state, "blocked");
  Runtime.blocked = false;
  assert.equal((await owner.quit()).state, "owned-server-closed");
  assert.equal(await owner.start(), false);
  assert.deepEqual(events, ["open:mcp", "listen", "control.close", "runtime.quit", "runtime.quit"]);
});

test("the main process starts the owner when ready and quits it with the app; no window or preload reaches it", () => {
  assert.match(sourceOf("main-startup.js"), /void ctx\.mcpOwner\?\.start\(\);/);
  assert.match(sourceOf("main-quit.js"), /ctx\.mcpOwner\.quit\(\)/);
  for (const name of ["preload.cjs", "workspace-picker-preload.cjs", "workspace-remote-preload.cjs", "player-chrome-preload.cjs", "main-ipc.js", "lifecycle-ipc.js"])
    assert.doesNotMatch(sourceOf(name), /mcpOwner|mcp-owner|managed-mcp|McpControl|OwnedMcpRuntime/, name);
});
