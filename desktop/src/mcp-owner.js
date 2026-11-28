// The app is the native host of the one MCP server owner (ADR 0175): it opens the owner's private profile, chooses the
// CLI itself and answers start, check and stop for `hz system serve mcp-owned-*` and Settings. No window, preload or
// IPC reaches it: the renderer can neither call it nor name an executable, profile, port or token.
import { lstatSync, mkdirSync } from "node:fs";
import { homedir } from "node:os";
import { isAbsolute, join } from "node:path";
import { McpControl } from "./managed-mcp-control.js";
import { OwnedMcpRuntime } from "./managed-mcp-runtime.js";
import { openProfile } from "./managed-profile.js";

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

/**
 * One owner for this app's lifetime. `profileRoot` (a path, or a function read at start) holds the server's private
 * profiles. `executable` is the app's own choice (the installed CLI, or the development
 * one); `log` gets bounded events only, never a token or diagnostics.
 */
export function createMcpOwner({
  profileRoot,
  configFolder = hzConfigFolder(),
  executable,
  log = () => {},
  Runtime = OwnedMcpRuntime,
  Control = McpControl,
  open = openProfile,
} = {}) {
  let control = null;
  let runtime = null;
  let starting = null;
  let quitting = null;
  let ended = false;
  return Object.freeze({
    /** Answer on the private socket; false when another host owns it or the folder is unsafe. Never throws. */
    start() {
      if (ended) return Promise.resolve(false);
      if (control) return Promise.resolve(true);
      starting ??= (async () => {
        try {
          const root = typeof profileRoot === "function" ? profileRoot() : profileRoot;
          if (typeof root !== "string" || !isAbsolute(root) || process.platform === "win32") throw new Error("unsupported");
          if (!configFolder) throw new Error("no absolute configuration folder");
          ownFolder(configFolder);
          const profile = open(root, { name: "mcp", channel: "stable" });
          const owned = new Runtime({ profile, executable, log });
          const answering = new Control(owned, configFolder);
          await answering.listen();
          if (ended) {
            await answering.close();
            return false;
          }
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
    /** Stop answering, then quit the server: its receipt says whether the owned server closed. A blocked quit may be
     * asked again; no new start follows either way. */
    quit() {
      ended = true;
      quitting ??= (async () => {
        await starting;
        const answering = control;
        control = null;
        await answering?.close().catch(() => {});
        const result = runtime ? await runtime.quit() : { state: "owned-server-closed", stop: null };
        log({ event: "mcp.owner.quit", outcome: result.state });
        return result;
      })().finally(() => {
        quitting = null;
      });
      return quitting;
    },
  });
}
