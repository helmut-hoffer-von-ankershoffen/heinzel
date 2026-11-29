// The app is the native host of the one MCP server owner (ADR 0175): it opens the owner's private profile, chooses the
// CLI itself and answers start, check and stop for `hz system serve mcp-owned-*` and Settings. No window, preload or
// IPC reaches it: the renderer can neither call it nor name an executable, profile, port or token.
import { execFile } from "node:child_process";
import {
  closeSync,
  constants,
  fstatSync,
  lstatSync,
  mkdirSync,
  openSync,
  readFileSync,
  realpathSync,
  renameSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { homedir } from "node:os";
import { basename, isAbsolute, join } from "node:path";
import { McpControl } from "./managed-mcp-control.js";
import { OwnedMcpRuntime } from "./managed-mcp-runtime.js";
import { openProfile } from "./managed-profile.js";

const byCodeUnit = (a, b) => (a < b ? -1 : a > b ? 1 : 0); // a bare sort, spelled out: never locale order

const APP_NAME = "hz";

/** A path as Python's `Path` spells it: no doubled slashes, no `.` parts, no trailing slash. */
function pathLike(value) {
  const parts = value.split("/").filter((part, index) => index === 0 || (part !== "" && part !== "."));
  return parts.join("/") || "/";
}

/**
 * hz's configuration folder, as Core's `user_config_dir` finds it (`src/heinzel/heads/_mcp_owner.py` `owner_folder`,
 * checked against this one): `HZ_CONFIG_HOME`, then `XDG_CONFIG_HOME/hz`, then the platform's folder; `~` and `~/...`
 * mean the home folder. Null for a relative value or `~user`, which the CLI refuses too. An app started from the Dock
 * does not see a shell's variables, so a CLI that sets them looks elsewhere and says where it looked.
 */
export function hzConfigFolder({ env = process.env, home = homedir(), platform = process.platform } = {}) {
  const resolved = (value) => {
    const expanded = value === "~" ? home : value.startsWith("~/") ? `${home}/${value.slice(2)}` : value;
    return isAbsolute(expanded) && !expanded.includes("\0") ? pathLike(expanded) : null;
  };
  if (env.HZ_CONFIG_HOME) return resolved(env.HZ_CONFIG_HOME);
  if (env.XDG_CONFIG_HOME) {
    const base = resolved(env.XDG_CONFIG_HOME);
    return base && pathLike(join(base, APP_NAME));
  }
  if (platform === "darwin") return join(home, "Library", "Application Support", APP_NAME);
  return join(home, ".config", APP_NAME);
}

/** A folder this user owns and others cannot write; created 0700 when missing. */
function ownFolder(path) {
  mkdirSync(path, { recursive: true, mode: 0o700 });
  const entry = lstatSync(path);
  if (!entry.isDirectory() || entry.uid !== process.getuid() || (entry.mode & 0o022)) throw new Error("unsafe folder");
}

const RECORD = "running.json";
const RECORD_LIMIT = 4096;
const QUIT_ATTEMPTS = 3;
const RELISTEN_ATTEMPTS = 5;

const PS_MS = 5_000;
const LEFTOVER_RETRY_MS = 30_000;
const LEFTOVER_ATTEMPTS = 5;
const LEFTOVER = "leftover.json";

function runPs(args) {
  return new Promise((resolve) => {
    execFile("/bin/ps", args, { encoding: "utf8", timeout: PS_MS, env: { LC_ALL: "C", PATH: "/usr/bin:/bin" } }, (error, stdout) =>
      resolve({ error, stdout: String(stdout ?? "") }),
    );
  });
}

/** Whether a pid exists, without signalling it: `kill(pid, 0)` delivers nothing. */
function exists(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return error?.code !== "ESRCH";
  }
}

/**
 * What one `ps` call says of a process: `{ state: "running", pid, ppid, started, command }`, `{ state: "gone" }` only
 * when ps found nothing and the kernel confirms no such pid, or `{ state: "unknown" }` when ps failed, timed out or
 * said something unexpected: an unknown process is never treated as gone.
 */
export async function processIdentity(pid, { run = runPs, alive = exists } = {}) {
  if (!Number.isSafeInteger(pid) || pid < 1) return { state: "unknown" };
  const { error, stdout } = await run(["-ww", "-o", "pid=,ppid=,lstart=,command=", "-p", String(pid)]);
  const line = stdout.trim();
  if (!line) return error?.code === 1 && !alive(pid) ? { state: "gone" } : { state: "unknown" };
  if (error || line.includes("\n")) return { state: "unknown" };
  // lstart is five fields in the C locale: "Sat Nov 28 20:17:01 2026".
  const match = /^(\d+)\s+(\d+)\s+(\S+\s+\S+\s+\d+\s+\d\d:\d\d:\d\d\s+\d{4})\s+(.+)$/.exec(line);
  if (!match || Number(match[1]) !== pid) return { state: "unknown" };
  return { state: "running", pid, ppid: Number(match[2]), started: match[3].replace(/\s+/g, " "), command: match[4] };
}

/** Read the record a previous owner left, only if it is this user's own private small file. */
function readRecord(path) {
  let descriptor;
  try {
    descriptor = openSync(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
    const file = fstatSync(descriptor);
    if (!file.isFile() || file.uid !== process.getuid() || (file.mode & 0o077) || file.size > RECORD_LIMIT) return null;
    const data = JSON.parse(readFileSync(descriptor, "utf8"));
    const keys = Object.keys(data ?? {}).sort(byCodeUnit).join(",");
    if (keys !== "command,directory,generation,owner,pid,port,started,version" || data.version !== 1) return null;
    if (!Number.isSafeInteger(data.pid) || data.pid < 2 || !Number.isSafeInteger(data.port)) return null;
    const owner = data.owner;
    if (!owner || !Number.isSafeInteger(owner.pid) || typeof owner.started !== "string") return null;
    return data;
  } catch {
    return null;
  } finally {
    if (descriptor !== undefined) closeSync(descriptor);
  }
}

function writeRecord(path, value) {
  const temporary = `${path}.${process.pid}.tmp`;
  writeFileSync(temporary, `${JSON.stringify(value)}\n`, { mode: 0o600, flag: "wx" });
  renameSync(temporary, path);
}

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const GENERATION = /^mcp-[0-9a-f]{24}$/;

/**
 * Whether `directory` is exactly one of this owner's generation profiles: `realpath(base)/development/mcp-<24 hex>`,
 * a real folder (not a link) of this user, under the parent profile `base` the runtime creates generations in.
 */
export function generationProfile(directory, base) {
  try {
    if (typeof directory !== "string" || !isAbsolute(directory) || !GENERATION.test(basename(directory))) return false;
    const expected = join(realpathSync(base), "development", basename(directory));
    if (directory !== expected) return false;
    const entry = lstatSync(directory);
    return entry.isDirectory() && !entry.isSymbolicLink() && entry.uid === process.getuid() && realpathSync(directory) === expected;
  } catch {
    return false;
  }
}

/**
 * A server a previous owner left running (a crash, or a quit that could not confirm its stop), stopped only when the
 * process still has the recorded start time and command line, that command is an owned `hz system serve mcp` on the
 * recorded port, and its owner is gone: the server is an orphan, or the recorded owner process no longer runs. A live
 * owner that only lost its lock keeps its server. Anything else is left alone. Its profile goes only once it is gone,
 * and only when it is exactly one of this owner's generation folders.
 */
export async function stopLeftover(
  record,
  { base, identity = processIdentity, kill = process.kill, waitMs = 5_000, log = () => {} },
) {
  const before = await identity(record.pid);
  const removeProfile = () => {
    if (generationProfile(record.directory, base)) rmSync(record.directory, { recursive: true, force: true });
    else log({ event: "mcp.owner.leftover-profile", outcome: "kept" });
  };
  if (before.state === "unknown") return "unknown";
  if (before.state === "gone") {
    removeProfile();
    return "gone";
  }
  const owned =
    before.started === record.started &&
    before.command === record.command &&
    record.command.includes(" system serve mcp ") &&
    record.command.includes(` --port ${record.port} `) &&
    record.command.endsWith(" --exit-with-stdin");
  if (!owned) return "foreign";
  if (before.ppid !== 1) {
    const owner = await identity(record.owner.pid);
    // Only a confirmed different or missing owner counts as gone; an unknown answer keeps the server.
    if (owner.state === "unknown") return "unknown";
    if (owner.state === "running" && owner.started === record.owner.started) return "owner-alive";
  }
  // "gone" or "changed" once ps confirms it; "same" while it is still there or ps cannot say.
  const now = async () => {
    const seen = await identity(record.pid);
    if (seen.state === "gone") return "gone";
    if (seen.state === "running" && (seen.started !== record.started || seen.command !== record.command)) return "gone";
    return "same";
  };
  for (const signal of ["SIGINT", "SIGKILL"]) {
    try {
      kill(record.pid, signal);
    } catch {
      /* Already gone. */
    }
    const deadline = Date.now() + waitMs;
    while (Date.now() < deadline && (await now()) === "same") await pause(100);
    if ((await now()) === "gone") {
      removeProfile();
      return signal === "SIGINT" ? "stopped" : "forced";
    }
  }
  return "unverified";
}

/**
 * One owner for this app's lifetime. `profileRoot` (a path, or a function read at start) holds the server's private
 * profiles. `executable` is the app's own choice (the installed CLI, or the development one); `log` gets bounded
 * events only, never a token or diagnostics. Its record of the running server (pid, start time, command line, never
 * the token) lets the next owner stop a server this one could not.
 */
export function createMcpOwner({
  profileRoot,
  configFolder = hzConfigFolder(),
  executable,
  log = () => {},
  Runtime = OwnedMcpRuntime,
  Control = McpControl,
  open = openProfile,
  identity = processIdentity,
  kill = process.kill,
  relistenMs = 1_000,
  quitPauseMs = 1_000,
  leftoverRetryMs = LEFTOVER_RETRY_MS,
} = {}) {
  let control = null;
  let runtime = null;
  let starting = null;
  let quitting = null;
  let ended = false;
  let root = null;
  let parent = null;
  const recordPath = () => join(configFolder, "mcp-owner", RECORD);
  // Record writes run in order, so a quick start and stop never leave a stale record behind.
  let recording = Promise.resolve();
  const record = (running) => {
    recording = recording.then(async () => {
      try {
        if (running === null) {
          rmSync(recordPath(), { force: true });
          return;
        }
        const [seen, self] = await Promise.all([identity(running.pid), identity(process.pid)]);
        if (seen.state !== "running" || self.state !== "running") {
          log({ event: "mcp.owner.record", outcome: "unwritten" });
          return;
        }
        writeRecord(recordPath(), {
          version: 1,
          ...running,
          started: seen.started,
          command: seen.command,
          owner: { pid: process.pid, started: self.started },
        });
      } catch {
        log({ event: "mcp.owner.record", outcome: "unwritten" });
      }
    });
  };
  const leftoverPath = () => join(configFolder, "mcp-owner", LEFTOVER);
  // A leftover ps could not judge stays recorded (moved aside, so this owner's own record cannot replace it) with its
  // profile, and is tried again a few times while the app runs.
  const clearLeftover = async (attempt = 0) => {
    const path = leftoverPath();
    const left = readRecord(path);
    if (!left || ended) return;
    const outcome = await stopLeftover(left, { base: parent, identity, kill, log });
    log({ event: "mcp.owner.leftover", outcome });
    if (outcome !== "unverified" && outcome !== "owner-alive" && outcome !== "unknown") {
      rmSync(path, { force: true });
      return;
    }
    if (outcome === "unknown" && attempt + 1 < LEFTOVER_ATTEMPTS && !ended)
      setTimeout(() => void clearLeftover(attempt + 1), leftoverRetryMs).unref?.();
  };
  // Answer again after a lost lock, when it can be taken back; the running server and its runtime stay.
  const relisten = async () => {
    for (let attempt = 0; attempt < RELISTEN_ATTEMPTS && !ended && !control; attempt += 1) {
      await pause(relistenMs);
      if (ended || control || !runtime) return;
      const answering = new Control(runtime, configFolder, { onLost: lost });
      try {
        await answering.listen();
      } catch {
        continue;
      }
      if (ended) {
        await answering.close();
        return;
      }
      control = answering;
      log({ event: "mcp.owner.relisten", outcome: "answering" });
      return;
    }
    log({ event: "mcp.owner.relisten", outcome: "unavailable" });
  };
  const lost = () => {
    control = null;
    log({ event: "mcp.owner.lock", outcome: "lost" });
    if (!ended) void relisten();
  };
  return Object.freeze({
    /** Answer on the private socket; false when another host owns it or the folder is unsafe. Never throws. */
    start() {
      if (ended) return Promise.resolve(false);
      if (control) return Promise.resolve(true);
      starting ??= (async () => {
        try {
          root = typeof profileRoot === "function" ? profileRoot() : profileRoot;
          if (typeof root !== "string" || !isAbsolute(root) || process.platform === "win32") throw new Error("unsupported");
          if (!configFolder) throw new Error("no absolute configuration folder");
          ownFolder(configFolder);
          const profile = open(root, { name: "mcp", channel: "stable" });
          parent = profile.directory;
          const owned = runtime ?? new Runtime({ profile, executable, log, record });
          const answering = new Control(owned, configFolder, { onLost: lost });
          await answering.listen();
          if (ended) {
            await answering.close();
            return false;
          }
          // Holding the lock: a recorded server is a previous owner's, set aside before this owner records its own.
          if (readRecord(recordPath()) && !readRecord(leftoverPath())) renameSync(recordPath(), leftoverPath());
          await clearLeftover();
          runtime = owned;
          control = answering;
          log({ event: "mcp.owner.start", outcome: "answering" });
          return true;
        } catch {
          log({ event: "mcp.owner.start", outcome: "unavailable" });
          return false;
        }
      })().finally(() => {
        starting = null;
      });
      return starting;
    },
    /** Stop answering, then quit the server, asking again a few times while its stop is unconfirmed. A server still
     * unconfirmed then ends with the app's pipe, and its record lets the next owner stop it. */
    quit() {
      ended = true;
      quitting ??= (async () => {
        await starting;
        const answering = control;
        control = null;
        await answering?.close().catch(() => {});
        let result = { state: "owned-server-closed", stop: null };
        for (let attempt = 0; runtime && attempt < QUIT_ATTEMPTS; attempt += 1) {
          if (attempt) await pause(quitPauseMs);
          result = await runtime.quit();
          if (result.state !== "blocked") break;
        }
        log({ event: "mcp.owner.quit", outcome: result.state });
        return result;
      })().finally(() => {
        quitting = null;
      });
      return quitting;
    },
  });
}
