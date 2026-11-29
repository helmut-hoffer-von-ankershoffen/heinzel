import { type ChildProcess, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import {
  chmodSync,
  closeSync,
  constants,
  fstatSync,
  lstatSync,
  mkdirSync,
  openSync,
  realpathSync,
  renameSync,
  rmSync,
  unlinkSync,
} from "node:fs";
import { createServer, type Server, type Socket } from "node:net";
import { join } from "node:path";
import type { McpReady, McpStopped, OwnedMcpRuntime } from "./mcp-runtime.js";

/** Where CLI and web find the one owner (ADR 0175): beneath hz's configuration folder, which the native host names. */
export const CONTROL_FOLDER = "mcp-owner";
export const CONTROL_SOCKET = "control.sock";
const LOCK = "owner.lock";
const REQUEST_LIMIT = 256;
const WAITING_LIMIT = 4;
const REQUEST_MS = 5_000;
const OPERATIONS = new Set(["start", "check", "stop"]);

export type McpControlOp = "start" | "check" | "stop";
export type McpRefusal = "failed" | "busy" | "not-running" | "invalid";
export type McpControlAnswer =
  | { readonly version: 1; readonly op: McpControlOp; readonly receipt: McpReady | McpStopped }
  | { readonly version: 1; readonly op: McpControlOp | null; readonly refused: McpRefusal };

export class McpControlError extends Error {
  constructor() {
    super("The MCP control socket is unavailable or another owner already answers it.");
  }
}

type Runtime = Pick<OwnedMcpRuntime, "start" | "check" | "stop">;

/** One request line: exactly `{"version": 1, "op": ...}`. Anything else (an executable, port, token...) is refused. */
export function parseRequest(line: string): McpControlOp | null {
  if (Buffer.byteLength(line) > REQUEST_LIMIT) return null;
  let value: unknown;
  try {
    value = JSON.parse(line);
  } catch {
    return null;
  }
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const data = value as Record<string, unknown>;
  const keys = Object.keys(data).sort((a, b) => (a < b ? -1 : a > b ? 1 : 0)); // code units, never locale order
  if (keys.length !== 2 || keys[0] !== "op" || keys[1] !== "version" || data.version !== 1) return null;
  return typeof data.op === "string" && OPERATIONS.has(data.op) ? (data.op as McpControlOp) : null;
}

/** Only the typed receipt fields leave the native parent; never the token or the child's diagnostics. */
function receipt(value: McpReady | McpStopped): McpReady | McpStopped {
  if ("readiness" in value) {
    const { generation, endpoint, state, readiness, ownership, descendants, tools } = value;
    return Object.freeze({ generation, endpoint, state, readiness, ownership, descendants, tools });
  }
  const { generation, state, ownedServer, descendants, forced, termination } = value;
  return Object.freeze({ generation, state, ownedServer, descendants, forced, termination });
}

function privateFolder(path: string, owner: number): void {
  const entry = lstatSync(path);
  if (!entry.isDirectory() || entry.isSymbolicLink() || entry.uid !== owner || (entry.mode & 0o077) !== 0)
    throw new McpControlError();
}

/** The command that holds an exclusive kernel lock on file descriptor 3 until its stdin closes (the parent's death). */
export function lockCommand(platform: NodeJS.Platform = process.platform): readonly [string, readonly string[]] {
  const hold = ["/bin/sh", "-c", "printf 'ready\\n'; exec /bin/cat"];
  if (platform === "darwin") return ["/usr/bin/lockf", ["-t", "0", "/dev/fd/3", ...hold]];
  if (platform === "linux") return ["/usr/bin/flock", ["--nonblock", "/proc/self/fd/3", ...hold]];
  throw new McpControlError();
}

/**
 * Hold `owner.lock` in the private folder for as long as this host lives. Only one host can hold it, so whatever
 * socket it finds there is stale and may be replaced; the lock ends with the helper when this process's pipe closes.
 */
function holdLock(path: string, owner: number, launch: typeof spawn, timeoutMs: number): Promise<ChildProcess> {
  let descriptor: number | undefined;
  try {
    descriptor = openSync(
      path,
      constants.O_RDWR | constants.O_CREAT | constants.O_NOFOLLOW | constants.O_NONBLOCK,
      0o600,
    );
    const file = fstatSync(descriptor);
    if (!file.isFile() || file.uid !== owner || file.nlink !== 1 || (file.mode & 0o077) !== 0)
      throw new McpControlError();
    const [command, args] = lockCommand();
    const child = launch(command, [...args], { stdio: ["pipe", "pipe", "ignore", descriptor], shell: false });
    closeSync(descriptor);
    descriptor = undefined;
    return new Promise((resolve, reject) => {
      let output = "";
      let settled = false;
      const fail = () => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        child.stdin?.destroy();
        child.kill();
        reject(new McpControlError());
      };
      const timer = setTimeout(fail, timeoutMs);
      child.once("error", fail);
      child.once("close", fail);
      child.stdin?.on("error", () => undefined);
      child.stdout?.on("data", (chunk: Buffer) => {
        output += chunk.toString("utf8");
        if (output === "ready\n" && !settled) {
          settled = true;
          clearTimeout(timer);
          resolve(child);
        } else if (!"ready\n".startsWith(output)) fail();
      });
    });
  } catch {
    if (descriptor !== undefined) closeSync(descriptor);
    return Promise.reject(new McpControlError());
  }
}

function listen(server: Server, path: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const failed = (error: Error) => reject(error);
    server.once("error", failed);
    server.listen({ path, exclusive: true }, () => {
      server.off("error", failed);
      resolve();
    });
  });
}

/**
 * Under the lock: bind a fresh name in the 0700 folder, make it 0600 before anyone can see it under the public name,
 * then rename it over whatever stale socket is there. A path that is not this user's socket is never replaced.
 */
async function claim(server: Server, folder: string, path: string, owner: number): Promise<number> {
  try {
    const stale = lstatSync(path);
    if (!stale.isSocket() || stale.uid !== owner) throw new McpControlError();
  } catch (error) {
    if (!(error && typeof error === "object" && "code" in error && error.code === "ENOENT")) throw error;
  }
  // Short: a socket path is limited to about 104 bytes on macOS.
  const fresh = join(folder, `.c-${randomBytes(6).toString("hex")}`);
  await listen(server, fresh);
  try {
    chmodSync(fresh, 0o600);
    const bound = lstatSync(fresh);
    if (!bound.isSocket() || bound.uid !== owner || (bound.mode & 0o777) !== 0o600) throw new McpControlError();
    renameSync(fresh, path);
    return bound.ino;
  } catch (error) {
    rmSync(fresh, { force: true });
    throw error;
  }
}

/**
 * The one owner's private control socket (ADR 0175). The native host passes hz's configuration folder and its own
 * runtime; a request can only name an operation. Requests run one at a time; a few more may wait, the rest are busy.
 */
export class McpControl {
  readonly #runtime: Runtime;
  readonly #path: string;
  readonly #launch: typeof spawn;
  readonly #lockMs: number;
  readonly #onLost: () => void;
  #server: Server | null = null;
  #lock: ChildProcess | null = null;
  #inode: number | null = null;
  #queue: Promise<unknown> = Promise.resolve();
  #waiting = 0;
  #attempted = false;

  constructor(
    runtime: Runtime,
    configFolder: string,
    {
      launch = spawn,
      lockMs = 5_000,
      onLost = () => {},
    }: { launch?: typeof spawn; lockMs?: number; onLost?: () => void } = {},
  ) {
    if (!process.getuid) throw new McpControlError();
    this.#runtime = runtime;
    this.#launch = launch;
    this.#lockMs = lockMs;
    this.#onLost = onLost;
    this.#path = join(configFolder, CONTROL_FOLDER, CONTROL_SOCKET);
  }

  get path(): string {
    return this.#path;
  }

  async listen(): Promise<void> {
    if (this.#server || !process.getuid) throw new McpControlError();
    const owner = process.getuid();
    const folder = join(this.#path, "..");
    try {
      const parent = realpathSync(join(folder, ".."));
      const entry = lstatSync(parent);
      if (!entry.isDirectory() || entry.uid !== owner) throw new McpControlError();
      mkdirSync(folder, { mode: 0o700 });
    } catch (error) {
      if (!(error && typeof error === "object" && "code" in error && error.code === "EEXIST"))
        throw new McpControlError();
    }
    let lock: ChildProcess | null = null;
    const server = createServer({ allowHalfOpen: false }, (socket) => this.#serve(socket));
    try {
      privateFolder(folder, owner);
      lock = await holdLock(join(folder, LOCK), owner, this.#launch, this.#lockMs);
      privateFolder(folder, owner);
      this.#inode = await claim(server, folder, this.#path, owner);
      privateFolder(folder, owner);
    } catch {
      server.close();
      lock?.stdin?.destroy();
      lock?.kill();
      throw new McpControlError();
    }
    this.#server = server;
    this.#lock = lock;
    // A lost lock is a lost claim: stop answering rather than risk a second owner.
    lock.once("close", () => {
      if (this.#lock !== lock) return;
      void this.close().then(() => {
        try {
          this.#onLost();
        } catch {
          /* The host decides whether to listen again. */
        }
      });
    });
  }

  /** Stop answering and give up the lock; the server itself stays as it is (the native host's quit stops it). */
  async close(): Promise<void> {
    const server = this.#server;
    const lock = this.#lock;
    this.#server = this.#lock = null;
    if (!server) return;
    await new Promise<void>((resolve) => server.close(() => resolve()));
    try {
      // Still under the lock: the public name is only removed while it is this host's own socket.
      if (lstatSync(this.#path).ino === this.#inode) unlinkSync(this.#path);
    } catch {
      /* Already gone. */
    }
    this.#inode = null;
    // A lost lock has already ended its helper: there is no close left to wait for.
    if (lock && lock.exitCode === null && lock.signalCode === null) {
      const ended = new Promise((resolve) => lock.once("close", resolve));
      lock.stdin?.end();
      await ended;
    }
  }

  /** Run one operation in order, as a socket request does; the native host may call it too. */
  run(op: McpControlOp): Promise<McpControlAnswer> {
    if (this.#waiting >= WAITING_LIMIT) return Promise.resolve(Object.freeze({ version: 1, op, refused: "busy" }));
    this.#waiting += 1;
    const next = this.#queue.then(() => this.#execute(op));
    this.#queue = next.catch(() => undefined);
    return next.finally(() => {
      this.#waiting -= 1;
    });
  }

  async #execute(op: McpControlOp): Promise<McpControlAnswer> {
    try {
      if (op === "start") {
        this.#attempted = true;
        return Object.freeze({ version: 1, op, receipt: receipt(await this.#runtime.start()) });
      }
      if (op === "check") return Object.freeze({ version: 1, op, receipt: receipt(await this.#runtime.check()) });
      const stopped = await this.#runtime.stop();
      if (stopped.state === "stopped") this.#attempted = false;
      return Object.freeze({ version: 1, op, receipt: receipt(stopped) });
    } catch {
      const refused: McpRefusal = op === "check" && !this.#attempted ? "not-running" : "failed";
      return Object.freeze({ version: 1, op, refused });
    }
  }

  #serve(socket: Socket): void {
    let buffer = "";
    let answered = false;
    socket.setEncoding("utf8");
    socket.setTimeout(REQUEST_MS, () => socket.destroy());
    const reply = (answer: McpControlAnswer) => {
      if (!socket.destroyed) socket.end(`${JSON.stringify(answer)}\n`);
    };
    socket.on("error", () => undefined);
    socket.on("data", (chunk: string) => {
      if (answered) return;
      buffer += chunk;
      const end = buffer.indexOf("\n");
      if (end < 0 && Buffer.byteLength(buffer) <= REQUEST_LIMIT) return;
      answered = true;
      const op = end < 0 ? null : parseRequest(buffer.slice(0, end));
      if (!op) {
        reply(Object.freeze({ version: 1, op: null, refused: "invalid" }));
        return;
      }
      // The answer can take a server start; the request timeout covers only reading the request.
      socket.setTimeout(0);
      void this.run(op).then(reply);
    });
  }
}
