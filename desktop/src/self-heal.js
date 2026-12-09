// The Mac app's background watcher: the installed hz's `system doctor heal` at start and every 5 minutes.
//
// The daemon can't repair itself while launchd does not run it, and the web server may be the part that is down, so
// the app's own process asks too. The repair, its rate limit, backoff and the one escalation live in hz
// (`hz system doctor heal`); this only starts it. Only the packaged Mac app watches: a development run never touches
// the person's own services. A run never overlaps the one before it.
import { execFile as nodeExecFile } from "node:child_process";

export const INTERVAL_MS = 5 * 60 * 1000;
export const FIRST_DELAY_MS = 30 * 1000; // after start: the owned service may still be coming up
export const HEAL_TIMEOUT_MS = 15 * 60 * 1000;
export const HEAL_ARGUMENTS = Object.freeze(["system", "doctor", "heal", "--json"]);

export function createSelfHeal({
  executable,
  execFile = nodeExecFile,
  setTimer = setTimeout,
  clearTimer = clearTimeout,
  intervalMs = INTERVAL_MS,
  firstDelayMs = FIRST_DELAY_MS,
  log = () => {},
} = {}) {
  let timer = null;
  let running = false;
  let stopped = true;

  function schedule(delay) {
    if (stopped) return;
    timer = setTimer(tick, delay);
    timer?.unref?.();
  }

  function once() {
    if (running) return Promise.resolve(null);
    let command;
    try { command = executable(); } catch { return Promise.resolve(null); }
    running = true;
    return new Promise((resolve) => {
      try {
        execFile(command, [...HEAL_ARGUMENTS], {
          timeout: HEAL_TIMEOUT_MS,
          shell: false,
          windowsHide: true,
          // No bytecode writes: an update may be removing the tool's lib while the child imports.
          env: { ...process.env, HZ_CALLER: "desktop-self-heal", HZ_UPDATE_CHECK: "false", PYTHONDONTWRITEBYTECODE: "1" },
        }, (error, stdout) => {
          running = false;
          let outcome = null;
          try { outcome = JSON.parse(stdout)?.outcome ?? null; } catch { outcome = null; }
          log(error ? `self-heal: ${error.code ?? "error"}` : `self-heal: ${outcome}`);
          resolve(outcome);
        });
      } catch {
        running = false;
        resolve(null);
      }
    });
  }

  function tick() {
    timer = null;
    void once().finally(() => schedule(intervalMs));
  }

  return {
    start() {
      if (!stopped) return;
      stopped = false;
      schedule(firstDelayMs);
    },
    stop() {
      stopped = true;
      if (timer !== null) clearTimer(timer);
      timer = null;
    },
    once,
    get running() { return running; },
  };
}
