import assert from "node:assert/strict";
import { type ChildProcess, type ExecFileOptions, execFile, spawn } from "node:child_process";
import { EventEmitter } from "node:events";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { PassThrough } from "node:stream";
import test from "node:test";
import { McpRuntimeError, type McpRuntimeEvent, OwnedMcpRuntime, ownedMcpActions } from "../src/mcp-runtime.js";
import { openProfile } from "../src/profile.js";

function childFixture() {
  const child = Object.assign(new EventEmitter(), {
    pid: 12345,
    exitCode: null,
    signalCode: null,
    stdin: new PassThrough(),
    stderr: new PassThrough(),
  }) as unknown as ChildProcess;
  return child;
}
function close(child: ChildProcess, signal: NodeJS.Signals | null = null) {
  Object.assign(child, { exitCode: signal ? null : 0, signalCode: signal });
  child.emit("exit", child.exitCode, signal);
  child.emit("close", child.exitCode, signal);
}

function fixture(t: test.TestContext) {
  // The profile resolves its root (macOS: /var is /private/var), so HOME is compared with the resolved root.
  const root = realpathSync(mkdtempSync(join(tmpdir(), "hz-mcp-runtime-")));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const profile = openProfile(join(root, "profiles"), { name: "fictional", channel: "development" });
  const children: ChildProcess[] = [],
    signals: NodeJS.Signals[] = [],
    events: McpRuntimeEvent[] = [];
  const commands: {
    args: readonly string[];
    environment: NodeJS.ProcessEnv | undefined;
    cwd: unknown;
    input: string;
  }[] = [];
  let tokenCount = 0;
  const controls = {
    closed: true,
    marker: true,
    checkFails: false,
    invalidReceipt: false,
    exitDuringCheck: false,
    ignoreInt: false,
    ignoreKill: false,
    holdCheck: false,
    releaseCheck: null as (() => void) | null,
    noServer: false,
    stderrError: false,
    probeError: false,
    onChecked: () => {},
  };
  const records: unknown[] = [];
  const runtime = new OwnedMcpRuntime({
    profile,
    executable: () => "/fictional/fixed-hz",
    record: (running) => records.push(running),
    startupMs: 50,
    stopMs: 15,
    forceMs: 15,
    log: (event) => events.push(event),
    availablePort: async () => 8123,
    portClosed: async () => {
      if (controls.probeError) throw new Error("fictional transport diagnostic");
      return controls.closed;
    },
    launch: ((file: string, args: readonly string[], options: ExecFileOptions) => {
      assert.equal(file, "/fictional/fixed-hz");
      assert.deepEqual(args, [
        "system",
        "serve",
        "mcp",
        "--transport",
        "streamable-http",
        "--host",
        "127.0.0.1",
        "--port",
        "8123",
        "--exit-with-stdin",
      ]);
      assert.equal(options.shell, false);
      assert.deepEqual((options as { stdio?: unknown }).stdio, ["pipe", "ignore", "pipe"]);
      assert.equal(options.cwd, options.env?.HOME);
      if (controls.noServer) throw new Error("fictional launch diagnostic");
      const child = childFixture();
      children.push(child);
      child.kill = (signal = "SIGTERM") => {
        assert.equal(typeof signal, "string");
        signals.push(signal as NodeJS.Signals);
        if ((signal === "SIGINT" && controls.ignoreInt) || (signal === "SIGKILL" && controls.ignoreKill)) return true;
        close(child, signal as NodeJS.Signals);
        return true;
      };
      setImmediate(() => {
        child.emit("spawn");
        if (controls.stderrError) child.stderr?.emit("error", new Error("fictional private pipe failure"));
        if (controls.marker)
          child.stderr?.emit("data", Buffer.from("Uvicorn running on http://127.0.0.1:8123 (fixture)\n"));
      });
      return child;
    }) as unknown as typeof spawn,
    command: ((
      file: string,
      args: readonly string[],
      options: ExecFileOptions,
      callback: (error: Error | null, stdout: string, stderr: string) => void,
    ) => {
      assert.equal(file, "/fictional/fixed-hz");
      assert.equal(options.shell, false);
      const child = childFixture();
      const call = { args, environment: options.env, cwd: options.cwd, input: "" };
      commands.push(call);
      child.stdin?.on("data", (data: Buffer) => {
        call.input += data.toString();
      });
      const complete = () => {
        let output: object;
        if (args.includes("mcp-token"))
          output = { token: `hzmcp_${String(++tokenCount).padStart(43, "a")}`, scope: "read" };
        else {
          if (controls.checkFails) {
            callback(new Error("fictional bearer diagnostic"), "", "");
            close(child);
            return;
          }
          if (controls.exitDuringCheck) close(children.at(-1) as ChildProcess);
          controls.onChecked();
          output = controls.invalidReceipt
            ? { mcp_readiness: "initialized", tools: -1 }
            : { mcp_readiness: "initialized", tools: 12, worker_ownership: "unverified" };
        }
        callback(null, JSON.stringify(output), "");
        close(child);
      };
      setImmediate(() => {
        if (args.includes("mcp-check") && controls.holdCheck) controls.releaseCheck = complete;
        else complete();
      });
      return child;
    }) as unknown as typeof execFile,
  });
  return { root, runtime, controls, children, signals, events, commands, records };
}

test("authenticated own-generation readiness, check, scoped stop and restart use distinct private read credentials", async (t) => {
  const f = fixture(t);
  const first = await f.runtime.start();
  assert.deepEqual(
    { ...first, generation: "fictional" },
    {
      generation: "fictional",
      endpoint: "http://127.0.0.1:8123/mcp",
      state: "ready",
      readiness: "authenticated-initialized",
      ownership: "retained-child",
      descendants: "unverified",
      tools: 12,
    },
  );
  assert.equal((await f.runtime.check()).generation, first.generation);
  const stopped = await f.runtime.stop();
  assert.equal(stopped.ownedServer, "closed");
  assert.equal(stopped.descendants, "unverified");
  assert.deepEqual(await f.runtime.stop(), stopped, "repeated stop must preserve prior descendant uncertainty");
  const second = await f.runtime.start();
  assert.notEqual(second.generation, first.generation);
  const tokens = f.commands.filter((command) => command.args.includes("mcp-token"));
  assert.equal(tokens.length, 2);
  assert.notEqual(tokens[0]?.environment?.HOME, tokens[1]?.environment?.HOME);
  for (const token of tokens) {
    assert.deepEqual(token.args, [
      "system",
      "serve",
      "mcp-token",
      "create",
      "--actor",
      "managed-local",
      "--scope",
      "read",
      "--expires",
      "1h",
      "--json",
    ]);
    assert.equal(token.environment?.HZ_PLUGINS_ENABLED, "false");
    assert.equal(token.environment?.HZ_UPDATE_CHECK, "false");
    assert.equal(token.cwd, token.environment?.HOME);
    assert.equal(token.environment?.XDG_CONFIG_DIRS, join(String(token.environment?.HOME), "site"));
    assert(token.environment?.HOME?.startsWith(f.root));
    assert.equal(token.input, "");
  }
  // A stopped generation's private profile is removed with its server; the running one keeps its empty hz.toml.
  assert(!existsSync(String(tokens[0]?.cwd)));
  assert.equal(readFileSync(join(String(tokens[1]?.cwd), "hz.toml"), "utf8"), "");
  assert.deepEqual(f.records, [
    { generation: first.generation, pid: 12345, port: 8123, directory: tokens[0]?.cwd },
    null,
    { generation: second.generation, pid: 12345, port: 8123, directory: tokens[1]?.cwd },
  ]);
  assert.equal(f.children.at(-1)?.stdin?.writableEnded, false, "the parent pipe stays open while the app lives");
  const checks = f.commands.filter((command) => command.args.includes("mcp-check"));
  assert.notEqual(checks[0]?.input, checks.at(-1)?.input);
  for (const command of f.commands) assert.doesNotMatch(JSON.stringify(command.args), /hzmcp_/);
  assert.doesNotMatch(JSON.stringify([first, stopped, second, f.events]), /hzmcp_|private|bearer/);
  assert.equal((await f.runtime.quit()).state, "owned-server-closed");
  await assert.rejects(f.runtime.start(), McpRuntimeError);
});

for (const reason of ["checkFails", "invalidReceipt", "exitDuringCheck", "stderrError"] as const) {
  test(`${reason}: listener output alone and a stale/dead child never become ready`, async (t) => {
    const f = fixture(t);
    f.controls[reason] = true;
    await assert.rejects(f.runtime.start(), McpRuntimeError);
    assert.equal((await f.runtime.stop()).state, "stopped");
    assert(!f.events.some((event) => event.event === "mcp.runtime.start" && event.outcome === "ready"));
  });
}

test("occupied/escaped listener retains generation after child close and refuses restart", async (t) => {
  const f = fixture(t);
  await f.runtime.start();
  f.controls.closed = false;
  const result = await f.runtime.stop();
  assert.equal(result.state, "unverified");
  assert.equal(result.ownedServer, "unverified");
  await assert.rejects(f.runtime.start(), McpRuntimeError);
  Object.assign(f.children[0] as ChildProcess, { pid: 99999 });
  assert.equal((await f.runtime.quit()).state, "blocked");
  assert.deepEqual(f.signals, ["SIGINT"]);
});

test("leader exit without stdio closure never probes or clears an uncertain generation", async (t) => {
  const f = fixture(t);
  await f.runtime.start();
  f.children[0]?.emit("exit", 0, null);
  assert.equal((await f.runtime.stop()).state, "unverified");
  assert.deepEqual(f.signals, []);
  await assert.rejects(f.runtime.start(), McpRuntimeError);
  close(f.children[0] as ChildProcess);
  assert.equal((await f.runtime.stop()).ownedServer, "closed");
  assert.equal((await f.runtime.start()).state, "ready");
  await f.runtime.stop();
});

test("bounded forced stop remains explicit; unresponsive owned child prevents restart", async (t) => {
  const f = fixture(t);
  f.controls.ignoreInt = true;
  await f.runtime.start();
  const forced = await f.runtime.stop();
  assert.equal(forced.forced, true);
  assert.equal(forced.termination, "forced");
  assert.equal(forced.ownedServer, "closed");
  assert.deepEqual(f.signals, ["SIGINT", "SIGKILL"]);
  await f.runtime.start();
  f.controls.ignoreKill = true;
  assert.equal((await f.runtime.stop()).state, "unverified");
  await assert.rejects(f.runtime.start(), McpRuntimeError);
  close(f.children.at(-1) as ChildProcess);
  await f.runtime.stop();
});

test("unexpected leader exit remains visible in repeated stop and quit despite owned endpoint closure", async (t) => {
  const f = fixture(t);
  await f.runtime.start();
  const child = f.children[0];
  assert(child);
  Object.assign(child, { exitCode: 17, signalCode: null });
  child.emit("exit", 17, null);
  child.emit("close", 17, null);
  const stopped = await f.runtime.stop();
  assert.equal(stopped.ownedServer, "closed");
  assert.equal(stopped.termination, "unexpected");
  assert.equal((await f.runtime.quit()).stop.termination, "unexpected");
  assert.equal((await f.runtime.stop()).descendants, "unverified");
  assert.deepEqual(f.signals, []);
});

test("uncertain Quit can retry cleanup but its terminal request never permits a new launch", async (t) => {
  const f = fixture(t);
  f.controls.ignoreInt = f.controls.ignoreKill = true;
  await f.runtime.start();
  const first = f.runtime.quit();
  assert.equal(first, f.runtime.quit());
  assert.equal((await first).state, "blocked");
  f.controls.ignoreInt = f.controls.ignoreKill = false;
  const after = await f.runtime.quit();
  assert.equal(after.state, "owned-server-closed");
  assert.equal(after.stop.descendants, "unverified");
  await assert.rejects(f.runtime.start(), McpRuntimeError);
  assert.equal(f.children.length, 1);
});

test("stop/check/start races are single flight and a late handshake cannot clear or ready a later generation", async (t) => {
  const f = fixture(t);
  await f.runtime.start();
  f.controls.holdCheck = true;
  const checking = f.runtime.check();
  const rejected = assert.rejects(checking, McpRuntimeError);
  await new Promise(setImmediate);
  await assert.rejects(f.runtime.check(), McpRuntimeError);
  assert.equal((await f.runtime.stop()).state, "unverified");
  await assert.rejects(f.runtime.start(), McpRuntimeError);
  f.controls.releaseCheck?.();
  await rejected;
  f.controls.holdCheck = false;
  assert.equal((await f.runtime.stop()).ownedServer, "closed");
  const next = await f.runtime.start();
  close(f.children[0] as ChildProcess);
  assert.equal((await f.runtime.check()).generation, next.generation);
  await f.runtime.stop();
});

test("native authority/cancellation exposes typed state and accepts no renderer configuration overrides", async (t) => {
  const f = fixture(t);
  let authorized = true,
    confirmed = false;
  const actions = ownedMcpActions(
    f.runtime,
    () => authorized,
    async () => confirmed,
  );
  assert.equal(await actions.start(), null);
  assert.equal(f.children.length, 0);
  confirmed = true;
  assert.equal((await actions.start())?.readiness, "authenticated-initialized");
  assert.equal((await actions.stop())?.descendants, "unverified");
  authorized = false;
  await assert.rejects(actions.start(), McpRuntimeError);
  assert.equal(f.children.length, 1);
  const failingGuard = ownedMcpActions(
    f.runtime,
    () => {
      throw new Error("fictional sensitive guard diagnostic");
    },
    async () => true,
  );
  await assert.rejects(
    failingGuard.start(),
    (error: unknown) => error instanceof McpRuntimeError && !error.message.includes("sensitive"),
  );
});

test("authority revoked during authenticated check stops the owned child without returning readiness", async (t) => {
  const f = fixture(t);
  let authorized = true;
  f.controls.onChecked = () => {
    authorized = false;
  };
  const actions = ownedMcpActions(
    f.runtime,
    () => authorized,
    async () => true,
  );
  await assert.rejects(actions.start(), McpRuntimeError);
  assert.deepEqual(f.signals, ["SIGINT"]);
  assert.equal(f.children.length, 1);
  assert.equal((await f.runtime.stop()).state, "stopped");
});

for (const kind of ["start", "check"] as const) {
  test(`throwing final native guard after ${kind} stops the owned child and sanitizes its diagnostic`, async (t) => {
    const f = fixture(t);
    if (kind === "check") await f.runtime.start();
    let guards = 0;
    const actions = ownedMcpActions(
      f.runtime,
      () => {
        if (++guards === 3) throw new Error("fictional sensitive final guard");
        return true;
      },
      async () => true,
    );
    await assert.rejects(
      actions[kind](),
      (error: unknown) => error instanceof McpRuntimeError && !error.message.includes("sensitive"),
    );
    assert.equal(guards, 3);
    assert.deepEqual(f.signals, ["SIGINT"], "the failing final guard must clean up before rejecting");
    assert.equal((await f.runtime.quit()).stop.ownedServer, "closed");
  });
}

test("pending native consent is single flight and changed authority cannot mint a credential or launch", async (t) => {
  const f = fixture(t);
  let authorized = true;
  let answer: ((confirmed: boolean) => void) | undefined;
  const actions = ownedMcpActions(
    f.runtime,
    () => authorized,
    () =>
      new Promise((resolve) => {
        answer = resolve;
      }),
  );
  const starting = actions.start();
  await assert.rejects(actions.start(), McpRuntimeError);
  await assert.rejects(actions.stop(), McpRuntimeError);
  await assert.rejects(actions.check(), McpRuntimeError);
  authorized = false;
  answer?.(true);
  await assert.rejects(starting, McpRuntimeError);
  assert.equal(f.commands.length, 0);
  assert.equal(f.children.length, 0);
});

test("a failed endpoint-closure observation fences restart and remains blocked at quit", async (t) => {
  const f = fixture(t);
  await f.runtime.start();
  f.controls.probeError = true;
  assert.equal((await f.runtime.stop()).ownedServer, "unverified");
  await assert.rejects(f.runtime.start(), McpRuntimeError);
  assert.equal((await f.runtime.quit()).state, "blocked");
});

test("startup timeout and actual synchronous launch refusal cannot fabricate readiness", async (t) => {
  const f = fixture(t);
  f.controls.marker = false;
  await assert.rejects(f.runtime.start(), McpRuntimeError);
  assert.equal((await f.runtime.stop()).state, "stopped");
  f.controls.noServer = true;
  await assert.rejects(f.runtime.start(), McpRuntimeError);
  assert.equal((await f.runtime.stop()).ownedServer, "not-created");
});

test("structured start/check/stop/quit events pair outcomes and exclude credentials and paths", async (t) => {
  const f = fixture(t);
  await f.runtime.start();
  await f.runtime.check();
  await f.runtime.stop();
  await assert.rejects(f.runtime.check(), McpRuntimeError);
  const quit = await f.runtime.quit();
  assert.equal(quit.stop.descendants, "unverified", "Quit must retain uncertainty after an earlier completed stop");
  assert.equal(quit.stop.ownedServer, "closed");
  assert.notEqual(quit.stop.generation, null);
  for (const kind of ["start", "check", "stop", "quit"]) {
    const events = f.events.filter((event) => event.event === `mcp.runtime.${kind}`);
    assert.equal(
      events.filter((event) => event.phase === "start").length,
      events.filter((event) => event.phase === "outcome").length,
    );
  }
  assert.doesNotMatch(JSON.stringify(f.events), /hzmcp_|HOME|8123|fictional|token|diagnostic/);
});

test("actual isolated Core CLI authenticates, initializes, stops and restarts its owned HTTP server", {
  timeout: 30_000,
}, async (t) => {
  const root = mkdtempSync(join(tmpdir(), "hz-mcp-real-runtime-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const profile = openProfile(join(root, "profiles"), { name: "fictional", channel: "development" });
  const events: McpRuntimeEvent[] = [];
  const runtime = new OwnedMcpRuntime({
    profile,
    executable: () => resolve("../../.venv/bin/hz"),
    log: (event) => events.push(event),
  });
  try {
    const first = await runtime.start();
    assert.equal(first.readiness, "authenticated-initialized");
    assert(first.tools > 0);
    const unauthenticated = await fetch(first.endpoint, {
      headers: { Accept: "application/json, text/event-stream" },
      signal: AbortSignal.timeout(1000),
    });
    assert.equal(unauthenticated.status, 401);
    assert.equal((await runtime.check()).generation, first.generation);
    const stopped = await runtime.stop();
    assert.equal(stopped.ownedServer, "closed");
    assert.equal(stopped.descendants, "unverified");
    await assert.rejects(fetch(first.endpoint, { signal: AbortSignal.timeout(1000) }));
    const next = await runtime.start();
    assert.notEqual(next.generation, first.generation);
    assert.equal((await runtime.check()).generation, next.generation);
    assert.doesNotMatch(JSON.stringify([first, next, stopped, events]), /hzmcp_/);
    const quit = await runtime.quit();
    assert.equal(quit.state, "owned-server-closed");
    assert.equal(quit.stop.descendants, "unverified");
  } finally {
    const stopped = await runtime.stop();
    assert.equal(stopped.state, "stopped", "the isolated Core fixture must close its actual owned server");
  }
});

test("an actual foreign loopback listener is neither accepted nor stopped", { timeout: 20_000 }, async (t) => {
  const root = mkdtempSync(join(tmpdir(), "hz-mcp-foreign-runtime-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const server = createServer((socket) => socket.end());
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => server.close());
  const address = server.address();
  assert(address && typeof address !== "string");
  const profile = openProfile(join(root, "profiles"), { name: "fictional", channel: "development" });
  const runtime = new OwnedMcpRuntime({
    profile,
    executable: () => resolve("../../.venv/bin/hz"),
    availablePort: async () => address.port,
  });
  await assert.rejects(runtime.start(), McpRuntimeError);
  assert.equal(server.listening, true);
  assert.equal((await runtime.stop()).state, "unverified");
  await assert.rejects(runtime.start(), McpRuntimeError);
});

test("an actual Core listener with a mismatched read bearer cannot become ready", { timeout: 20_000 }, async (t) => {
  const root = mkdtempSync(join(tmpdir(), "hz-mcp-wrong-token-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const profile = openProfile(join(root, "profiles"), { name: "fictional", channel: "development" });
  const events: McpRuntimeEvent[] = [];
  let minted = 0,
    launched = 0,
    checked = 0;
  let authenticationStatus: Promise<number> | null = null;
  const runtime = new OwnedMcpRuntime({
    profile,
    executable: () => resolve("../../.venv/bin/hz"),
    log: (event) => events.push(event),
    launch: ((file: string, args: readonly string[], options: ExecFileOptions) => {
      launched++;
      return spawn(file, [...args], { ...options });
    }) as unknown as typeof spawn,
    command: ((
      file: string,
      args: readonly string[],
      options: ExecFileOptions,
      callback: (error: Error | null, stdout: string, stderr: string) => void,
    ) => {
      if (args.includes("mcp-check")) {
        checked++;
        authenticationStatus = fetch(String(args[4]), {
          headers: { Authorization: `Bearer hzmcp_${"x".repeat(43)}`, Accept: "application/json, text/event-stream" },
          signal: AbortSignal.timeout(1000),
        }).then((response) => response.status);
      }
      return execFile(file, [...args], options, (error, stdout, stderr) => {
        let output = String(stdout);
        if (!error && args.includes("mcp-token")) {
          const token: unknown = JSON.parse(output);
          assert(token && typeof token === "object");
          minted++;
          // A fictional valid-format credential is deliberately not registered with this actual Core server.
          output = JSON.stringify({ ...token, token: `hzmcp_${"x".repeat(43)}` });
        }
        callback(error, output, String(stderr));
      });
    }) as unknown as typeof execFile,
  });
  try {
    await assert.rejects(runtime.start(), McpRuntimeError);
    assert.equal(minted, 1);
    assert.equal(launched, 1);
    assert.equal(checked, 1);
    assert.equal(await authenticationStatus, 401);
    assert(!events.some((event) => event.event === "mcp.runtime.start" && event.outcome === "ready"));
    assert.equal((await runtime.stop()).state, "stopped");
  } finally {
    assert.equal((await runtime.stop()).state, "stopped");
  }
});

// The app packages and starts the owner (ADR 0175), but no renderer preload or IPC handler can reach it.
test("no renderer preload or IPC handler reaches the owned runtime or its HTTP controls", () => {
  for (const path of [
    "../src/main.js",
    "../src/main-ipc.js",
    "../src/lifecycle-ipc.js",
    "../src/preload.cjs",
    "../src/workspace-picker-preload.cjs",
    "../src/workspace-remote-preload.cjs",
    "../src/player-chrome-preload.cjs",
  ]) {
    assert.doesNotMatch(
      readFileSync(path, "utf8"),
      /mcp-runtime|mcp-owner|mcpOwner|mcp-http-start|mcp-http-stop|startMcpHttp|stopMcpHttp/,
    );
  }
});

test("actual Core remains private and update-off under polluted caller, site and explicit configuration", {
  timeout: 25_000,
}, async (t) => {
  const root = mkdtempSync(join(tmpdir(), "hz-mcp-isolation-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const caller = join(root, "caller"),
    site = join(root, "caller-site"),
    home = join(root, "caller-home");
  for (const directory of [caller, site, home]) mkdirSync(directory, { mode: 0o700 });
  writeFileSync(join(caller, "hz.toml"), "invalid fictional caller config = [");
  mkdirSync(join(site, "hz"));
  writeFileSync(join(site, "hz/config.toml"), "invalid fictional site config = [");
  const executable = join(root, "guarded-fixture-hz");
  writeFileSync(
    executable,
    `#!${resolve("../../.venv/bin/python")}\n${readFileSync("../../tests/fixtures/mcp_runtime_cli.py", "utf8")}`,
    { mode: 0o700 },
  );
  const driver = resolve("test/mcp-runtime-isolation.mjs");
  const output = await new Promise<string>((resolve, reject) => {
    execFile(
      process.execPath,
      [driver, root, executable],
      {
        cwd: caller,
        env: {
          PATH: "/usr/bin:/bin",
          HOME: home,
          HZ_UPDATE_CHECK: "true",
          XDG_CONFIG_DIRS: site,
          HZ_CONFIG: join(caller, "hz.toml"),
        },
        encoding: "utf8",
        timeout: 20_000,
      },
      (error, stdout) => {
        if (error) reject(error);
        else resolve(stdout);
      },
    );
  });
  const result: unknown = JSON.parse(output);
  assert(result && typeof result === "object" && "audits" in result && Number(result.audits) >= 4);
  assert.deepEqual(
    { ...result, audits: 4 },
    { audits: 4, private: true, updates: 0, external: 0, ready: true, stopped: true },
  );
});
