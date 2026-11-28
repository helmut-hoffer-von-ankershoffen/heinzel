import { type ChildProcess, execFile, spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { rmSync, writeFileSync } from "node:fs";
import { createConnection, createServer } from "node:net";
import { isAbsolute, join } from "node:path";
import { openProfile, type Profile } from "./profile.js";

export interface McpReady {
  readonly generation: string;
  readonly endpoint: string;
  readonly state: "ready";
  readonly readiness: "authenticated-initialized";
  readonly ownership: "retained-child";
  readonly descendants: "unverified";
  readonly tools: number;
}
export interface McpStopped {
  readonly generation: string | null;
  readonly state: "stopped" | "unverified";
  readonly ownedServer: "not-created" | "closed" | "unverified";
  readonly descendants: "not-created" | "unverified";
  readonly forced: boolean;
  readonly termination: "not-created" | "graceful" | "forced" | "unexpected" | "unverified";
}
export interface McpQuit {
  readonly state: "owned-server-closed" | "blocked";
  readonly stop: McpStopped;
}
export interface McpRuntimeEvent {
  readonly event: "mcp.runtime.start" | "mcp.runtime.check" | "mcp.runtime.stop" | "mcp.runtime.quit";
  readonly phase: "start" | "outcome";
  readonly outcome?: "ready" | "failed" | "stopped" | "unverified" | "owned-server-closed" | "blocked";
  readonly generation: string | null;
}
/** What a later owner needs to recognise this generation's server if this process dies without stopping it. */
export interface McpRunning {
  readonly generation: string;
  readonly pid: number;
  readonly port: number;
  readonly directory: string;
}
export class McpRuntimeError extends Error {
  constructor() {
    super("The owned MCP server could not be verified. Keep its profile for recovery.");
  }
}
interface Options {
  readonly profile: Readonly<Profile>;
  readonly executable: () => string;
  readonly log?: (event: McpRuntimeEvent) => void;
  /** Told the retained child once it listens, and null once its server is verified closed (ADR 0175). */
  readonly record?: (running: McpRunning | null) => void;
  readonly launch?: typeof spawn;
  readonly command?: typeof execFile;
  readonly availablePort?: () => Promise<number>;
  readonly portClosed?: (port: number) => Promise<boolean>;
  readonly startupMs?: number;
  readonly stopMs?: number;
  readonly forceMs?: number;
}
interface Generation {
  readonly id: string;
  readonly directory: string;
  readonly executable: string;
  readonly environment: Record<string, string>;
  readonly abort: AbortController;
  readonly commands: Set<ChildProcess>;
  readonly prepared: Promise<void>;
  readonly preparedDone: () => void;
  endpoint: string;
  port: number;
  token: string;
  child: ChildProcess | null;
  exited: boolean;
  closed: boolean;
  forced: boolean;
  cancel: (() => void) | null;
  stopping: Promise<McpStopped> | null;
}
const unstarted = (): McpStopped =>
  Object.freeze({
    generation: null,
    state: "stopped",
    ownedServer: "not-created",
    descendants: "not-created",
    forced: false,
    termination: "not-created",
  });

/** Reserve an OS-selected loopback port. Authentication and retained-child checks still reject an occupation race. */
async function availablePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const socket = createServer();
    socket.once("error", () => reject(new McpRuntimeError()));
    socket.listen(0, "127.0.0.1", () => {
      const address = socket.address();
      socket.close(() => {
        if (!address || typeof address === "string") reject(new McpRuntimeError());
        else resolve(address.port);
      });
    });
  });
}
/** Only an explicit refusal proves this observation; timeout, reset and foreign listener all remain unverified. */
async function portClosed(port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const socket = createConnection({ host: "127.0.0.1", port });
    const done = (closed: boolean) => {
      socket.destroy();
      resolve(closed);
    };
    socket.setTimeout(300, () => done(false));
    socket.once("connect", () => done(false));
    socket.once("error", (error) => done("code" in error && error.code === "ECONNREFUSED"));
  });
}

/** Trusted profile/CLI authority only. No native bridge or renderer can select this runtime yet.
 *
 * Readiness is authenticated MCP initialization from a still-retained child in a fresh plugin-free profile.
 * Stop/restart concern that child and its exact listener, not arbitrary escaped descendants. Remaining descendant
 * uncertainty is always explicit; it cannot be turned into a whole-machine/process-tree cleanup claim.
 */
export class OwnedMcpRuntime {
  readonly #options: Options;
  readonly #startupMs: number;
  readonly #stopMs: number;
  readonly #forceMs: number;
  #generation: Generation | null = null;
  #lastStopped: McpStopped | null = null;
  #starting = false;
  #checking = false;
  #quitting: Promise<McpQuit> | null = null;
  #quitRequested = false;
  constructor(options: Options) {
    this.#options = { ...options, profile: Object.freeze({ ...options.profile }) };
    this.#startupMs = options.startupMs ?? 15_000;
    this.#stopMs = options.stopMs ?? 5_000;
    this.#forceMs = options.forceMs ?? 2_000;
    for (const ms of [this.#startupMs, this.#stopMs, this.#forceMs]) {
      if (!Number.isSafeInteger(ms) || ms < 1 || ms > 30_000) throw new McpRuntimeError();
    }
  }
  #record(running: McpRunning | null): void {
    try {
      this.#options.record?.(running === null ? null : Object.freeze({ ...running }));
    } catch {
      /* A record that cannot be kept cannot change ownership. */
    }
  }
  #event(event: McpRuntimeEvent): void {
    try {
      this.#options.log?.(Object.freeze(event));
    } catch {
      /* Diagnostics cannot change ownership. */
    }
  }
  #live(generation: Generation): boolean {
    return (
      this.#generation === generation &&
      !generation.abort.signal.aborted &&
      !generation.exited &&
      !generation.closed &&
      !!generation.child &&
      generation.child.exitCode === null &&
      generation.child.signalCode === null
    );
  }
  #command(generation: Generation, args: readonly string[], input = ""): Promise<string> {
    return new Promise((resolve, reject) => {
      let child: ChildProcess;
      try {
        if (generation.commands.size || generation.abort.signal.aborted) throw new McpRuntimeError();
        child = (this.#options.command ?? execFile)(
          generation.executable,
          [...args],
          {
            env: generation.environment,
            cwd: generation.directory,
            timeout: 10_000,
            maxBuffer: 8192,
            encoding: "utf8",
            shell: false,
            windowsHide: true,
            signal: generation.abort.signal,
          },
          (error, stdout) => {
            if (error) reject(new McpRuntimeError());
            else resolve(String(stdout));
          },
        );
        generation.commands.add(child);
        child.once("close", () => generation.commands.delete(child));
        child.stdin?.on("error", () => undefined);
        child.stdin?.end(input);
      } catch {
        reject(new McpRuntimeError());
      }
    });
  }
  #executable(): string {
    const executable = this.#options.executable();
    if (
      !isAbsolute(executable) ||
      Array.from(executable).some((part) => part.charCodeAt(0) < 32 || part.charCodeAt(0) === 127)
    ) {
      throw new McpRuntimeError();
    }
    return executable;
  }
  async start(): Promise<McpReady> {
    this.#event({ event: "mcp.runtime.start", phase: "start", generation: this.#generation?.id ?? null });
    let generation: Generation | null = null;
    try {
      if (this.#starting || this.#generation || this.#quitRequested || process.platform === "win32")
        throw new McpRuntimeError();
      this.#starting = true;
      const executable = this.#executable();
      // The native authority supplies a private parent Profile. Each generation gets separate state and bearer.
      const profile = openProfile(this.#options.profile.directory, {
        name: `mcp-${randomUUID().replaceAll("-", "").slice(0, 24)}`,
        channel: "development",
      });
      // Stop nearest-project discovery here, without inheriting caller or parent configuration.
      writeFileSync(join(profile.directory, "hz.toml"), "", { flag: "wx", mode: 0o600 });
      let preparedDone: () => void = () => {};
      const prepared = new Promise<void>((resolve) => {
        preparedDone = resolve;
      });
      generation = {
        id: profile.id,
        directory: profile.directory,
        executable,
        environment: {
          PATH: "/usr/bin:/bin",
          HOME: profile.directory,
          HZ_CONFIG_HOME: join(profile.directory, "config"),
          HZ_DATA_DIR: join(profile.directory, "data"),
          HZ_STATE_DIR: join(profile.directory, "state"),
          HZ_CACHE_DIR: join(profile.directory, "cache"),
          HZ_LOG_DIR: join(profile.directory, "logs"),
          HZ_PLUGINS_ENABLED: "false",
          HZ_AUTO_UPDATE: "false",
          HZ_UPDATE_CHECK: "false",
          XDG_CONFIG_DIRS: join(profile.directory, "site"),
        },
        abort: new AbortController(),
        commands: new Set(),
        prepared,
        preparedDone,
        endpoint: "",
        port: 0,
        token: "",
        child: null,
        exited: false,
        closed: false,
        forced: false,
        cancel: null,
        stopping: null,
      };
      this.#generation = generation;
      try {
        const token: unknown = JSON.parse(
          await this.#command(generation, [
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
          ]),
        );
        if (
          !token ||
          typeof token !== "object" ||
          !("token" in token) ||
          !("scope" in token) ||
          token.scope !== "read" ||
          typeof token.token !== "string" ||
          !/^hzmcp_[A-Za-z0-9_-]{43,4090}$/.test(token.token)
        ) {
          throw new McpRuntimeError();
        }
        generation.token = token.token;
        generation.port = await (this.#options.availablePort ?? availablePort)();
        if (
          generation.abort.signal.aborted ||
          !Number.isInteger(generation.port) ||
          generation.port < 1 ||
          generation.port > 65535
        )
          throw new McpRuntimeError();
        generation.endpoint = `http://127.0.0.1:${generation.port}/mcp`;
        const child = (this.#options.launch ?? spawn)(
          generation.executable,
          [
            "system",
            "serve",
            "mcp",
            "--transport",
            "streamable-http",
            "--host",
            "127.0.0.1",
            "--port",
            String(generation.port),
            // The server ends when this pipe does: it cannot outlive the app after a quit, crash or kill.
            "--exit-with-stdin",
          ],
          {
            env: generation.environment,
            cwd: generation.directory,
            shell: false,
            detached: false,
            windowsHide: true,
            stdio: ["pipe", "ignore", "pipe"],
          },
        );
        generation.child = child;
        const current = generation;
        // Never written and never ended here: only this process's end closes it.
        child.stdin?.on("error", () => undefined);
        child.on("error", () => current.cancel?.());
        child.stderr?.on("error", () => current.cancel?.());
        child.once("exit", () => {
          current.exited = true;
          current.cancel?.();
        });
        child.once("close", () => {
          current.closed = true;
          current.exited = true;
          current.cancel?.();
        });
      } finally {
        generation.preparedDone();
      }
      await this.#listener(generation);
      const pid = generation.child?.pid;
      if (pid) this.#record({ generation: generation.id, pid, port: generation.port, directory: generation.directory });
      const ready = await this.#check(generation);
      this.#event({ event: "mcp.runtime.start", phase: "outcome", outcome: "ready", generation: generation.id });
      return ready;
    } catch {
      if (generation) await this.#stop(generation);
      this.#event({
        event: "mcp.runtime.start",
        phase: "outcome",
        outcome: "failed",
        generation: generation?.id ?? null,
      });
      throw new McpRuntimeError();
    } finally {
      if (generation || !this.#generation) this.#starting = false;
    }
  }
  #listener(generation: Generation): Promise<void> {
    return new Promise((resolve, reject) => {
      let output = "";
      let done = false;
      const finish = (observed: boolean) => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        generation.child?.stderr?.removeListener("data", data);
        generation.child?.stderr?.resume();
        generation.cancel = null;
        if (observed && this.#live(generation)) resolve();
        else reject(new McpRuntimeError());
      };
      const timer = setTimeout(() => finish(false), this.#startupMs);
      const data = (chunk: Buffer) => {
        output += chunk.toString("utf8");
        if (output.length > 16_384) finish(false);
        else if (output.includes(`Uvicorn running on http://127.0.0.1:${generation.port} (`)) finish(true);
      };
      generation.cancel = () => finish(false);
      generation.child?.stderr?.on("data", data);
      if (!this.#live(generation) || !generation.child?.stderr) finish(false);
    });
  }
  async #check(generation: Generation): Promise<McpReady> {
    if (!this.#live(generation)) throw new McpRuntimeError();
    const raw: unknown = JSON.parse(
      await this.#command(
        generation,
        ["system", "serve", "mcp-check", "--url", generation.endpoint, "--token-stdin"],
        `${generation.token}\n`,
      ),
    );
    if (
      !this.#live(generation) ||
      !raw ||
      typeof raw !== "object" ||
      !("mcp_readiness" in raw) ||
      raw.mcp_readiness !== "initialized" ||
      !("worker_ownership" in raw) ||
      raw.worker_ownership !== "unverified" ||
      !("tools" in raw) ||
      !Number.isSafeInteger(raw.tools) ||
      Number(raw.tools) < 0
    )
      throw new McpRuntimeError();
    return Object.freeze({
      generation: generation.id,
      endpoint: generation.endpoint,
      state: "ready",
      readiness: "authenticated-initialized",
      ownership: "retained-child",
      descendants: "unverified",
      tools: Number(raw.tools),
    });
  }
  async check(): Promise<McpReady> {
    const generation = this.#generation;
    let reserved = false;
    this.#event({ event: "mcp.runtime.check", phase: "start", generation: generation?.id ?? null });
    try {
      if (!generation || this.#starting || this.#checking || generation.stopping || this.#quitRequested)
        throw new McpRuntimeError();
      this.#checking = reserved = true;
      const ready = await this.#check(generation);
      this.#event({ event: "mcp.runtime.check", phase: "outcome", outcome: "ready", generation: generation.id });
      return ready;
    } catch {
      this.#event({
        event: "mcp.runtime.check",
        phase: "outcome",
        outcome: "failed",
        generation: generation?.id ?? null,
      });
      throw new McpRuntimeError();
    } finally {
      if (reserved) this.#checking = false;
    }
  }
  #wait(generation: Generation, ms: number): Promise<boolean> {
    if ((!generation.child || generation.closed) && !generation.commands.size) return Promise.resolve(true);
    return new Promise((resolve) => {
      const children = [...generation.commands, ...(generation.child && !generation.closed ? [generation.child] : [])];
      const done = () => {
        if ((!generation.child || generation.closed) && !generation.commands.size) finish(true);
      };
      const finish = (closed: boolean) => {
        clearTimeout(timer);
        for (const child of children) child.removeListener("close", done);
        resolve(closed);
      };
      const timer = setTimeout(() => finish(false), ms);
      for (const child of children) child.once("close", done);
    });
  }
  #stop(generation: Generation): Promise<McpStopped> {
    if (generation.stopping) return generation.stopping;
    generation.abort.abort();
    generation.cancel?.();
    generation.stopping = (async () => {
      await generation.prepared;
      const signal = (name: NodeJS.Signals) => {
        const child = generation.child;
        if (!child || generation.exited || generation.closed || child.exitCode !== null || child.signalCode !== null)
          return;
        try {
          if (name === "SIGKILL") generation.forced = true;
          child.kill(name);
        } catch {
          /* Still bounded. */
        }
      };
      signal("SIGINT");
      let closed = await this.#wait(generation, this.#stopMs);
      if (!closed) {
        signal("SIGKILL");
        closed = await this.#wait(generation, this.#forceMs);
      }
      const transportClosed =
        closed && (!generation.child || (await (this.#options.portClosed ?? portClosed)(generation.port)));
      const stopped: McpStopped = Object.freeze({
        generation: generation.id,
        state: transportClosed ? "stopped" : "unverified",
        ownedServer: !generation.child && transportClosed ? "not-created" : transportClosed ? "closed" : "unverified",
        descendants: "unverified",
        forced: generation.forced,
        termination: !generation.child
          ? "not-created"
          : !closed
            ? "unverified"
            : generation.forced
              ? "forced"
              : generation.child.signalCode === "SIGINT" ||
                  generation.child.exitCode === 0 ||
                  generation.child.exitCode === 130
                ? "graceful"
                : "unexpected",
      });
      if (transportClosed) {
        generation.token = "";
        this.#lastStopped = stopped;
        if (this.#generation === generation) this.#generation = null;
        this.#record(null);
        // The generation's private profile (configuration, token store, logs) ends with its server.
        rmSync(generation.directory, { recursive: true, force: true });
      }
      return stopped;
    })()
      .catch(() =>
        Object.freeze({
          generation: generation.id,
          state: "unverified",
          ownedServer: "unverified",
          descendants: "unverified",
          forced: generation.forced,
          termination: "unverified",
        } satisfies McpStopped),
      )
      .finally(() => {
        generation.stopping = null;
      });
    return generation.stopping;
  }
  stop(): Promise<McpStopped> {
    const generation = this.#generation;
    this.#event({ event: "mcp.runtime.stop", phase: "start", generation: generation?.id ?? null });
    return (generation ? this.#stop(generation) : Promise.resolve(this.#lastStopped ?? unstarted())).then((result) => {
      this.#event({
        event: "mcp.runtime.stop",
        phase: "outcome",
        outcome: result.state,
        generation: result.generation,
      });
      return result;
    });
  }
  quit(): Promise<McpQuit> {
    if (this.#quitting) return this.#quitting;
    this.#quitRequested = true;
    this.#event({ event: "mcp.runtime.quit", phase: "start", generation: this.#generation?.id ?? null });
    this.#quitting = this.stop()
      .then((stop) => {
        const state = stop.state === "stopped" ? "owned-server-closed" : "blocked";
        this.#event({ event: "mcp.runtime.quit", phase: "outcome", outcome: state, generation: stop.generation });
        return Object.freeze({ state, stop });
      })
      .finally(() => {
        this.#quitting = null;
      });
    return this.#quitting;
  }
}

/** Future native adapter: no renderer-supplied executable, profile, endpoint, port or token parameter. */
export function ownedMcpActions(
  runtime: OwnedMcpRuntime,
  authorize: () => boolean,
  confirm: (action: "start" | "stop") => Promise<boolean>,
): { start: () => Promise<McpReady | null>; check: () => Promise<McpReady>; stop: () => Promise<McpStopped | null> } {
  let pending = false;
  const action = async <T>(kind: "start" | "check" | "stop", execute: () => Promise<T>): Promise<T | null> => {
    if (pending) throw new McpRuntimeError();
    pending = true;
    try {
      if (!authorize()) throw new McpRuntimeError();
      if (kind !== "check" && !(await confirm(kind))) return null;
      if (!authorize()) throw new McpRuntimeError();
      const result = await execute();
      let authorized = false;
      try {
        authorized = authorize();
      } catch {
        /* A throwing final guard also revokes authority. */
      }
      if (!authorized) {
        await runtime.stop();
        throw new McpRuntimeError();
      }
      return result;
    } catch {
      throw new McpRuntimeError();
    } finally {
      pending = false;
    }
  };
  return Object.freeze({
    start: () => action("start", () => runtime.start()),
    check: async () => {
      const result = await action("check", () => runtime.check());
      if (!result) throw new McpRuntimeError();
      return result;
    },
    stop: () => action("stop", () => runtime.stop()),
  });
}
