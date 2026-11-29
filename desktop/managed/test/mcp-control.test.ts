import assert from "node:assert/strict";
import { type ChildProcess, execFile, spawn } from "node:child_process";
import {
  chmodSync,
  closeSync,
  lstatSync,
  mkdirSync,
  mkdtempSync,
  openSync,
  readdirSync,
  readFileSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { createConnection } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve as resolve_ } from "node:path";
import test from "node:test";
import { lockCommand, McpControl, McpControlError, parseRequest } from "../src/mcp-control.js";
import type { McpReady, McpStopped } from "../src/mcp-runtime.js";

// Short paths: a Unix socket path is limited to about 104 bytes on macOS.
function folder(t: test.TestContext): string {
  const root = mkdtempSync(join(tmpdir(), "hzc-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  return root;
}

const ready = (generation = "g1"): McpReady =>
  Object.freeze({
    generation,
    endpoint: "http://127.0.0.1:8123/mcp",
    state: "ready",
    readiness: "authenticated-initialized",
    ownership: "retained-child",
    descendants: "unverified",
    tools: 3,
  });
const stopped = (state: McpStopped["state"] = "stopped"): McpStopped =>
  Object.freeze({
    generation: "g1",
    state,
    ownedServer: state === "stopped" ? "closed" : "unverified",
    descendants: "unverified",
    forced: false,
    termination: "graceful",
  });

function fakeRuntime() {
  const calls: string[] = [];
  const controls = {
    startFails: false,
    hold: null as Promise<void> | null,
    stopState: "stopped" as McpStopped["state"],
  };
  let running = false;
  const runtime = {
    async start() {
      calls.push("start");
      if (controls.hold) await controls.hold;
      if (controls.startFails) throw new Error("fictional start diagnostic /secret/path");
      running = true;
      // A runtime that leaked a token-like field must still not be forwarded.
      return Object.assign({ token: "hzmcp_fictional" }, ready()) as McpReady;
    },
    async check() {
      calls.push("check");
      if (!running) throw new Error("fictional");
      return ready();
    },
    async stop() {
      calls.push("stop");
      if (controls.stopState === "stopped") running = false;
      return stopped(controls.stopState);
    },
  };
  return { runtime, calls, controls };
}

function ask(path: string, line: string): Promise<Record<string, unknown>> {
  return new Promise((resolve, reject) => {
    const socket = createConnection({ path });
    let output = "";
    socket.setEncoding("utf8");
    socket.on("data", (chunk) => {
      output += chunk;
    });
    socket.on("error", reject);
    socket.on("end", () => resolve(JSON.parse(output) as Record<string, unknown>));
    socket.write(line);
  });
}

test("a request names only an operation", () => {
  assert.equal(parseRequest('{"version":1,"op":"start"}'), "start");
  assert.equal(parseRequest('{"op":"check","version":1}'), "check");
  assert.equal(parseRequest('{"version":1,"op":"stop"}'), "stop");
  for (const line of [
    '{"version":1,"op":"quit"}',
    '{"version":2,"op":"start"}',
    '{"version":1,"op":"start","executable":"/fictional/hz"}',
    '{"version":1,"op":"start","port":8123}',
    '{"version":1,"op":"start","token":"hzmcp_x"}',
    '{"version":1}',
    '[{"version":1,"op":"start"}]',
    '"start"',
    "not json",
    `{"version":1,"op":"start","pad":"${"x".repeat(300)}"}`,
  ])
    assert.equal(parseRequest(line), null, line);
});

test("the socket is private, answers receipts without a token and refuses overrides", async (t) => {
  const root = folder(t);
  const { runtime, calls } = fakeRuntime();
  const control = new McpControl(runtime, root);
  await control.listen();
  t.after(() => control.close());
  assert.equal(lstatSync(join(root, "mcp-owner")).mode & 0o777, 0o700);
  assert.equal(lstatSync(control.path).mode & 0o777, 0o600);

  assert.deepEqual(await ask(control.path, '{"version":1,"op":"check"}\n'), {
    version: 1,
    op: "check",
    refused: "not-running",
  });
  const started = await ask(control.path, '{"version":1,"op":"start"}\n');
  assert.deepEqual(started, { version: 1, op: "start", receipt: { ...ready() } });
  assert.doesNotMatch(JSON.stringify(started), /hzmcp_|token/);
  assert.equal((await ask(control.path, '{"version":1,"op":"check"}\n')).op, "check");
  assert.deepEqual(await ask(control.path, '{"version":1,"op":"start","executable":"/fictional"}\n'), {
    version: 1,
    op: null,
    refused: "invalid",
  });
  assert.deepEqual(await ask(control.path, `${"x".repeat(400)}`), { version: 1, op: null, refused: "invalid" });
  const stop = await ask(control.path, '{"version":1,"op":"stop"}\n');
  assert.deepEqual(stop.receipt, { ...stopped() });
  assert.equal((stop.receipt as McpStopped).descendants, "unverified");
  assert.deepEqual(calls, ["check", "start", "check", "stop"]);
});

test("a failed start says only failed and keeps check honest", async (t) => {
  const { runtime, controls } = fakeRuntime();
  controls.startFails = true;
  const control = new McpControl(runtime, folder(t));
  const start = await control.run("start");
  assert.deepEqual(start, { version: 1, op: "start", refused: "failed" });
  assert.doesNotMatch(JSON.stringify(start), /secret|diagnostic/);
  // After a start attempt the runtime may still hold a generation: check is failed, not not-running.
  assert.deepEqual(await control.run("check"), { version: 1, op: "check", refused: "failed" });
  controls.stopState = "unverified";
  assert.equal(((await control.run("stop")) as { receipt: McpStopped }).receipt.state, "unverified");
  assert.deepEqual(await control.run("check"), { version: 1, op: "check", refused: "failed" });
});

test("requests run one at a time and too many waiting are busy", async (t) => {
  const { runtime, calls, controls } = fakeRuntime();
  let release = () => {};
  controls.hold = new Promise((resolve) => {
    release = resolve;
  });
  const control = new McpControl(runtime, folder(t));
  const pending = [control.run("start"), control.run("check"), control.run("stop"), control.run("check")];
  assert.deepEqual(await control.run("start"), { version: 1, op: "start", refused: "busy" });
  assert.deepEqual(calls, ["start"]);
  release();
  const answers = await Promise.all(pending);
  assert.deepEqual(calls, ["start", "check", "stop", "check"]);
  assert.deepEqual(
    answers.map((answer) => ("receipt" in answer ? answer.receipt.state : answer.refused)),
    ["ready", "ready", "stopped", "not-running"],
  );
});

test("a second owner is refused while the first answers; a stale socket is replaced", async (t) => {
  const root = folder(t);
  const first = new McpControl(fakeRuntime().runtime, root);
  await first.listen();
  await assert.rejects(new McpControl(fakeRuntime().runtime, root).listen(), McpControlError);
  assert.equal((await ask(first.path, '{"version":1,"op":"stop"}\n')).op, "stop");
  await first.close();

  // A socket left behind by a host that died: a child binds it and is killed, so nothing unlinks it.
  const child = spawn(
    process.execPath,
    ["-e", "require('node:net').createServer().listen(process.argv[1], () => process.stdout.write('up'))", first.path],
    { stdio: ["ignore", "pipe", "ignore"] },
  );
  await new Promise((resolve) => child.stdout?.once("data", resolve));
  const exited = new Promise((resolve) => child.once("exit", resolve));
  child.kill("SIGKILL");
  await exited;
  assert(lstatSync(first.path).isSocket());
  const second = new McpControl(fakeRuntime().runtime, root);
  await second.listen();
  t.after(() => second.close());
  assert.equal((await ask(second.path, '{"version":1,"op":"check"}\n')).refused, "not-running");
});

test("the owner lock decides: an outside holder is refused, and the socket is made private without a umask", async (t) => {
  const root = folder(t);
  const owned = join(root, "mcp-owner");
  mkdirSync(owned, { mode: 0o700 });
  const descriptor = openSync(join(owned, "owner.lock"), "a+", 0o600);
  const [command, args] = lockCommand();
  const outside = spawn(command, [...args], { stdio: ["pipe", "pipe", "ignore", descriptor] });
  closeSync(descriptor);
  await new Promise((resolve) => outside.stdout?.once("data", resolve));
  await assert.rejects(new McpControl(fakeRuntime().runtime, root).listen(), McpControlError);
  assert.throws(() => lstatSync(join(owned, "control.sock")), /ENOENT/);
  const released = new Promise((resolve) => outside.once("close", resolve));
  outside.stdin?.end();
  await released;

  const umask = process.umask;
  const changes: unknown[] = [];
  process.umask = ((mask?: number) => {
    if (mask !== undefined) changes.push(mask);
    return 0o022;
  }) as typeof process.umask;
  const control = new McpControl(fakeRuntime().runtime, root);
  try {
    await control.listen();
  } finally {
    process.umask = umask;
  }
  assert.deepEqual(changes, []);
  assert.equal(lstatSync(control.path).mode & 0o777, 0o600);
  assert.deepEqual(
    readdirSync(owned).sort(),
    ["control.sock", "owner.lock"],
    "the fresh name was renamed, not left behind",
  );
  await control.close();
  assert.throws(() => lstatSync(control.path), /ENOENT/);
  // Closed, the lock is free again for the next host.
  const next = new McpControl(fakeRuntime().runtime, root);
  await next.listen();
  await next.close();
});

test("a lost lock stops the owner answering", async (t) => {
  const root = folder(t);
  let helper: ChildProcess | undefined;
  const launch = ((...parameters: Parameters<typeof spawn>) => {
    helper = spawn(...parameters);
    return helper;
  }) as typeof spawn;
  let lost = 0;
  const control = new McpControl(fakeRuntime().runtime, root, {
    launch,
    onLost: () => {
      lost += 1;
    },
  });
  await control.listen();
  t.after(() => control.close());
  assert(helper);
  const ended = new Promise((resolve) => helper?.once("close", resolve));
  helper.kill("SIGKILL");
  await ended;
  // Closing the server is asynchronous: wait for the host to be told, at most two seconds.
  for (let waited = 0; waited < 2_000 && lost === 0; waited += 20)
    await new Promise((resolve) => setTimeout(resolve, 20));
  assert.throws(() => lstatSync(control.path), /ENOENT/);
  assert.equal(lost, 1, "the host is told, so it can listen again");
});

test("a loose, linked or foreign folder is refused", async (t) => {
  const loose = folder(t);
  mkdirSync(join(loose, "mcp-owner"), { mode: 0o755 });
  chmodSync(join(loose, "mcp-owner"), 0o755);
  await assert.rejects(new McpControl(fakeRuntime().runtime, loose).listen(), McpControlError);

  const linked = folder(t);
  const elsewhere = join(linked, "elsewhere");
  mkdirSync(elsewhere, { mode: 0o700 });
  symlinkSync(elsewhere, join(linked, "mcp-owner"));
  await assert.rejects(new McpControl(fakeRuntime().runtime, linked).listen(), McpControlError);

  const file = folder(t);
  mkdirSync(join(file, "mcp-owner", "control.sock"), { recursive: true, mode: 0o700 });
  chmodSync(join(file, "mcp-owner"), 0o700);
  await assert.rejects(new McpControl(fakeRuntime().runtime, file).listen(), McpControlError);
});

test("the real Core client asks this socket and shows only the receipt", { timeout: 30_000 }, async (t) => {
  const root = folder(t);
  const { runtime, calls } = fakeRuntime();
  const control = new McpControl(runtime, root);
  await control.listen();
  t.after(() => control.close());
  const client = [
    "import sys",
    "from heinzel.heads import _mcp_owner as owner",
    "from heinzel.kernel import Settings",
    "settings = Settings(features=frozenset({'managed_mcp'}))",
    "print(owner.ask(sys.argv[1], settings).model_dump_json(exclude_none=True))",
  ].join("\n");
  const ask = (op: string) =>
    new Promise<Record<string, unknown>>((resolve, reject) => {
      execFile(
        resolve_("../../.venv/bin/python"),
        ["-I", "-c", client, op],
        { env: { PATH: "/usr/bin:/bin", HOME: root, HZ_CONFIG_HOME: root }, encoding: "utf8", timeout: 20_000 },
        (error, stdout) => (error ? reject(error) : resolve(JSON.parse(stdout) as Record<string, unknown>)),
      );
    });
  const started = await ask("start");
  assert.deepEqual(started, { op: "start", state: "ready", receipt: { ...ready() } });
  assert.doesNotMatch(JSON.stringify(started), /hzmcp_|token/);
  assert.equal((await ask("check")).state, "ready");
  const stop = await ask("stop");
  assert.equal(stop.state, "stopped");
  assert.equal((stop.receipt as McpStopped).descendants, "unverified");
  assert.deepEqual(calls, ["start", "check", "stop"]);
});

interface DesktopOwner {
  start(): Promise<boolean>;
  quit(): Promise<{ state: string }>;
}

test("the desktop owner runs the real Core server for the real hz CLI", { timeout: 90_000 }, async (t) => {
  const root = folder(t);
  const config = join(root, "c");
  const home = join(root, "h");
  mkdirSync(home, { mode: 0o700 });
  const executable = join(root, "fixture-hz");
  writeFileSync(
    executable,
    `#!${resolve_("../../.venv/bin/python")}\n${readFileSync("../../tests/fixtures/mcp_runtime_cli.py", "utf8")}`,
    { mode: 0o700 },
  );
  const desktop = (await import(new URL("../../../src/mcp-owner.js", import.meta.url).href)) as {
    createMcpOwner: (options: object) => DesktopOwner;
  };
  const owner = desktop.createMcpOwner({
    profileRoot: join(root, "p"),
    configFolder: config,
    executable: () => executable,
  });
  t.after(() => owner.quit());
  assert.equal(await owner.start(), true);
  const hz = (command: string) =>
    new Promise<{ code: number; answer: Record<string, unknown> }>((resolve, reject) => {
      execFile(
        resolve_("../../.venv/bin/python"),
        [
          "-I",
          "-m",
          "heinzel",
          "system",
          "serve",
          command,
          "--json",
          ...(command === "mcp-owned-check" ? [] : ["--yes"]),
        ],
        {
          env: {
            PATH: "/usr/bin:/bin",
            HOME: home,
            HZ_CONFIG_HOME: config,
            HZ_FEATURES: "managed_mcp",
            HZ_UPDATE_CHECK: "false",
          },
          cwd: home,
          encoding: "utf8",
          timeout: 60_000,
        },
        (error, stdout) => {
          const code = error ? Number((error as { code?: unknown }).code ?? 1) : 0;
          try {
            resolve({ code, answer: JSON.parse(stdout.trim().split("\n").at(-1) ?? "") as Record<string, unknown> });
          } catch {
            reject(error ?? new Error(stdout));
          }
        },
      );
    });
  const started = await hz("mcp-owned-start");
  assert.equal(started.code, 0, JSON.stringify(started.answer));
  assert.equal(started.answer.state, "ready");
  const receipt = started.answer.receipt as Record<string, unknown>;
  assert.equal(receipt.readiness, "authenticated-initialized");
  assert.equal(receipt.descendants, "unverified");
  assert.doesNotMatch(JSON.stringify(started.answer), /hzmcp_|token/);
  assert.equal((await hz("mcp-owned-check")).answer.state, "ready");
  const stopped = await hz("mcp-owned-stop");
  assert.equal(stopped.answer.state, "stopped");
  assert.equal((stopped.answer.receipt as Record<string, unknown>).ownedServer, "closed");
  assert.equal((await hz("mcp-owned-check")).answer.reason, "not-running");
  assert.equal((await owner.quit()).state, "owned-server-closed");
  assert.equal((await hz("mcp-owned-check")).answer.state, "unavailable");
});

test("the app and Core find the same configuration folder", { timeout: 60_000 }, async (t) => {
  const home = folder(t);
  const desktop = (await import(new URL("../../../src/mcp-owner.js", import.meta.url).href)) as {
    hzConfigFolder: (options: object) => string | null;
  };
  const matrix: Record<string, string>[] = [
    {},
    { XDG_CONFIG_HOME: "/x/xdg" },
    { XDG_CONFIG_HOME: "~/xdg" },
    { XDG_CONFIG_HOME: "relative" },
    { HZ_CONFIG_HOME: "/x/hz" },
    { HZ_CONFIG_HOME: "/x//hz/./a/" },
    { HZ_CONFIG_HOME: "~/hzc" },
    { HZ_CONFIG_HOME: "~" },
    { HZ_CONFIG_HOME: "relative/x" },
    { HZ_CONFIG_HOME: "~root/x" },
    { HZ_CONFIG_HOME: "", XDG_CONFIG_HOME: "/x/y" },
    { HZ_CONFIG_HOME: "/a", XDG_CONFIG_HOME: "/b" },
  ];
  const core = (env: Record<string, string>) =>
    new Promise<string>((resolve, reject) => {
      execFile(
        resolve_("../../.venv/bin/python"),
        [
          "-I",
          "-c",
          "from heinzel.heads._mcp_owner import owner_folder\nfound = owner_folder()\nprint('' if found is None else found)",
        ],
        { env: { PATH: "/usr/bin:/bin", HOME: home, ...env }, encoding: "utf8", timeout: 30_000 },
        (error, stdout) => (error ? reject(error) : resolve(stdout.trim())),
      );
    });
  for (const env of matrix) {
    const app = desktop.hzConfigFolder({ env, home, platform: process.platform }) ?? "";
    assert.equal(app, await core(env), JSON.stringify(env));
  }
});

test("a crashed app takes its real Core server with it, and the next owner clears the record", {
  timeout: 90_000,
}, async (t) => {
  const root = folder(t);
  const config = join(root, "c");
  const executable = join(root, "fixture-hz");
  writeFileSync(
    executable,
    `#!${resolve_("../../.venv/bin/python")}\n${readFileSync("../../tests/fixtures/mcp_runtime_cli.py", "utf8")}`,
    { mode: 0o700 },
  );
  const app = spawn(process.execPath, [resolve_("test/mcp-owner-crash.mjs"), root, config, executable], {
    stdio: ["ignore", "pipe", "inherit"],
  });
  t.after(() => app.kill("SIGKILL"));
  let output = "";
  app.stdout?.setEncoding("utf8");
  await new Promise<void>((resolve, reject) => {
    app.stdout?.on("data", (chunk: string) => {
      output += chunk;
      if (output.endsWith("\n")) resolve();
    });
    app.once("exit", () => reject(new Error(`the fictional app ended: ${output}`)));
  });
  const answer = JSON.parse(output) as { receipt: { endpoint: string; state: string } };
  assert.equal(answer.receipt.state, "ready");
  const port = Number(new URL(answer.receipt.endpoint).port);
  const record = JSON.parse(readFileSync(join(config, "mcp-owner", "running.json"), "utf8")) as {
    pid: number;
    directory: string;
  };
  assert(record.pid > 1);
  assert(lstatSync(record.directory).isDirectory());
  const gone = new Promise((resolve) => app.once("exit", resolve));
  app.kill("SIGKILL");
  await gone;
  const refused = () =>
    new Promise<boolean>((resolve) => {
      const probe = createConnection({ host: "127.0.0.1", port });
      probe.once("connect", () => {
        probe.destroy();
        resolve(false);
      });
      probe.once("error", (error) => resolve("code" in error && error.code === "ECONNREFUSED"));
    });
  let closed = false;
  for (let waited = 0; waited < 30_000 && !closed; waited += 200) {
    closed = await refused();
    if (!closed) await new Promise((resolve) => setTimeout(resolve, 200));
  }
  assert(closed, "the server ended with the app's pipe");
  const alive = () => {
    try {
      process.kill(record.pid, 0);
      return true;
    } catch {
      return false;
    }
  };
  for (let waited = 0; waited < 30_000 && alive(); waited += 200)
    await new Promise((resolve) => setTimeout(resolve, 200));
  assert(!alive(), "the server process itself ended, not only its listener");
  const desktop = (await import(new URL("../../../src/mcp-owner.js", import.meta.url).href)) as {
    createMcpOwner: (options: object) => DesktopOwner;
  };
  const events: { event: string; outcome: string }[] = [];
  const next = desktop.createMcpOwner({
    profileRoot: join(root, "p"),
    configFolder: config,
    executable: () => executable,
    log: (event: { event: string; outcome: string }) => events.push(event),
  });
  t.after(() => next.quit());
  assert.equal(await next.start(), true);
  assert.deepEqual(
    events.filter((event) => event.event === "mcp.owner.leftover"),
    [{ event: "mcp.owner.leftover", outcome: "gone" }],
  );
  assert.throws(() => lstatSync(join(config, "mcp-owner", "running.json")), /ENOENT/);
  assert.throws(() => lstatSync(record.directory), /ENOENT/, "the crashed generation's own profile is removed");
  await next.quit();
});
