import { lstatSync, mkdirSync, realpathSync, unlinkSync } from "node:fs";
import { createConnection, createServer, type Server, type Socket } from "node:net";
import { join } from "node:path";
import type { McpReady, McpStopped, OwnedMcpRuntime } from "./mcp-runtime.js";

/** Where CLI and web find the one owner (ADR 0175): beneath hz's configuration folder, which the native host names. */
export const CONTROL_FOLDER = "mcp-owner";
export const CONTROL_SOCKET = "control.sock";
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
  const keys = Object.keys(data).sort();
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

/** Whether something answers at `path`: only an explicit refusal (or a missing path) says no one does. */
function answers(path: string): Promise<boolean> {
  return new Promise((resolve) => {
    const socket = createConnection({ path });
    const done = (value: boolean) => {
      socket.destroy();
      resolve(value);
    };
    socket.setTimeout(300, () => done(true));
    socket.once("connect", () => done(true));
    socket.once("error", (error) =>
      done(!("code" in error && (error.code === "ECONNREFUSED" || error.code === "ENOENT"))),
    );
  });
}

function listen(server: Server, path: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const failed = (error: Error) => reject(error);
    server.once("error", failed);
    // The socket is created 0600: a 0177 umask spans only this bind, in this single-threaded process.
    const previous = process.umask(0o177);
    try {
      server.listen({ path, exclusive: true }, () => {
        server.off("error", failed);
        resolve();
      });
    } finally {
      process.umask(previous);
    }
  });
}

/** A replaced path is never unlinked: only the same stale socket inode of this owner, still refusing, is removed. */
async function claim(server: Server, path: string, owner: number): Promise<void> {
  try {
    await listen(server, path);
    return;
  } catch (error) {
    if (!(error && typeof error === "object" && "code" in error && error.code === "EADDRINUSE")) throw error;
  }
  const before = lstatSync(path);
  if (!before.isSocket() || before.uid !== owner || (await answers(path))) throw new McpControlError();
  const after = lstatSync(path);
  if (after.ino !== before.ino || after.dev !== before.dev) throw new McpControlError();
  unlinkSync(path);
  await listen(server, path);
}

/**
 * The one owner's private control socket (ADR 0175). The native host passes hz's configuration folder and its own
 * runtime; a request can only name an operation. Requests run one at a time; a few more may wait, the rest are busy.
 */
export class McpControl {
  readonly #runtime: Runtime;
  readonly #path: string;
  #server: Server | null = null;
  #queue: Promise<unknown> = Promise.resolve();
  #waiting = 0;
  #attempted = false;

  constructor(runtime: Runtime, configFolder: string) {
    if (!process.getuid) throw new McpControlError();
    this.#runtime = runtime;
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
    const server = createServer({ allowHalfOpen: false }, (socket) => this.#serve(socket));
    try {
      privateFolder(folder, owner);
      await claim(server, this.#path, owner);
      const socket = lstatSync(this.#path);
      if (!socket.isSocket() || socket.uid !== owner || (socket.mode & 0o177) !== 0) throw new McpControlError();
      privateFolder(folder, owner);
    } catch {
      server.close();
      throw new McpControlError();
    }
    this.#server = server;
  }

  /** Stop answering; the server itself stays as it is (the native host's quit stops it). */
  close(): Promise<void> {
    const server = this.#server;
    this.#server = null;
    if (!server) return Promise.resolve();
    return new Promise((resolve) => server.close(() => resolve()));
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
