import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { randomBytes, randomUUID } from "node:crypto";

/** Per window, the newest rows kept; finished rows beyond it drop off first. */
export const MAX_DOWNLOAD_ROWS = 12;
const MAX_NAME = 120;
// File systems stop at 255 bytes: this leaves room for " (999)" and a partial-file suffix.
const MAX_NAME_BYTES = 200;
// Programs, scripts, installers and system hooks: these are saved and shown with a warning, and never opened by the app.
// The row offers only "Show in Finder", so nothing the site sent runs because of a click in the built-in browser.
const RISKY = new Set(["app", "action", "bat", "cmd", "com", "command", "csh", "dmg", "exe", "hta", "jar", "js", "jse", "lnk", "msi",
  "pkg", "pif", "pl", "ps1", "py", "rb", "scr", "sh", "terminal", "tool", "vbs", "workflow", "wsf", "zsh", "mpkg", "iso", "webloc",
  "inetloc", "fileloc", "service", "scpt", "applescript", "configprofile", "mobileconfig", "appex", "prefpane", "saver", "qlgenerator"]);

/** Drops the dots and spaces at the end; a loop, so a long run of them from a site costs linear time. */
function trimNameEnd(name) {
  let end = name.length;
  while (end > 0 && (name[end - 1] === "." || name[end - 1] === " ")) end--;
  return name.slice(0, end);
}

/** The name cut to the length and byte limits, between characters, with its extension kept. */
function shortName(name) {
  const full = path.extname(name);
  const ext = full.slice(0, 16);
  let stem = "";
  for (const char of name.slice(0, name.length - full.length)) {
    const next = stem + char + ext;
    if (next.length > MAX_NAME || Buffer.byteLength(next) > MAX_NAME_BYTES) break;
    stem += char;
  }
  return stem + ext;
}

/** A file name that cannot leave the folder, hide itself or carry control characters; never empty. */
export function safeFileName(value) {
  const base = String(value ?? "").split(/[\\/]/).pop().normalize("NFC")
    .replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069:*?"<>|]/gu, "_").trim().replace(/^\.+/, "");
  return trimNameEnd(shortName(trimNameEnd(base))) || "download";
}

/** True for file types that run when opened; they are saved and never opened. */
export function isRiskyName(name) {
  const parts = String(name).toLowerCase().split(".");
  return parts.length > 1 && parts.slice(1).some((part) => RISKY.has(part));
}

/** "name.ext", else "name (1).ext", "name (2).ext": the first free name, reserved with an empty file so two downloads never share one. */
export function reserveName(directory, wanted, { fsApi = fs } = {}) {
  const ext = path.extname(wanted);
  const stem = ext ? wanted.slice(0, -ext.length) : wanted;
  for (let n = 0; n < 1000; n++) {
    const name = n === 0 ? wanted : `${stem} (${n})${ext}`;
    const target = path.join(directory, name);
    try { fsApi.closeSync(fsApi.openSync(target, "wx", 0o600)); return target; }
    catch (error) { if (error?.code !== "EEXIST") throw error; }
  }
  return path.join(directory, `${stem} ${randomBytes(4).toString("hex")}${ext}`);
}

/**
 * Marks a saved file as downloaded from the web, so macOS Gatekeeper checks it before it first runs. Set here because
 * the app's Info.plist does not quarantine what the app writes (LSFileQuarantineEnabled would mark its own files too).
 */
export function quarantine(file, { platform = process.platform, run = execFileSync, now = Date.now } = {}) {
  if (platform !== "darwin") return;
  const value = `0083;${Math.floor(now() / 1000).toString(16)};Heinzel;${randomUUID().toUpperCase()}`;
  run("/usr/bin/xattr", ["-w", "com.apple.quarantine", value, file], { stdio: "ignore", timeout: 5000 });
}

/**
 * Downloads of the website partition (ADR 0140: the person's click saves a file, nothing else happens). Every download
 * ends in a row the person can see: progress, done, failed with a reason, or cancelled. Nothing is ever opened here.
 * `directory()` is the person's Downloads folder; `reveal(path)` shows one saved file in the file manager;
 * `ownerOf(contents)` is the window whose panel shows the row,
 * or null to refuse the download; `mark(path)` quarantines a saved file, and a file it cannot mark is removed; `changed(window)` tells the surface to publish.
 */
export function createDownloads({ directory, reveal, ownerOf, changed = () => {}, mark = quarantine, fsApi = fs, id = () => randomBytes(6).toString("hex") }) {
  const rows = new Map();
  const items = new Map();
  const forWindow = (window) => [...rows.values()].filter((row) => row.window === window);
  const trim = (window) => {
    const mine = forWindow(window);
    for (const row of mine) {
      if (mine.length <= MAX_DOWNLOAD_ROWS) break;
      if (row.state === "progressing") continue;
      rows.delete(row.id);
      mine.splice(mine.indexOf(row), 1);
    }
  };
  // A reserved empty file is a leftover once the download did not complete.
  const dropPlaceholder = (row) => {
    try { if (row.path && fsApi.statSync(row.path).size === 0) fsApi.unlinkSync(row.path); } catch { /* already gone */ }
  };
  // Whatever the download left on disk carries the quarantine mark, or does not stay.
  const marked = (row) => {
    try { if (!row.path || !fsApi.existsSync(row.path)) return true; mark(row.path); return true; }
    catch {
      try { fsApi.unlinkSync(row.path); } catch { /* already gone */ }
      return false;
    }
  };
  const fail = (row, reason) => {
    row.state = "failed";
    row.reason = reason;
    dropPlaceholder(row);
    changed(row.window);
  };
  const refuse = (event, item, window, name, reason) => {
    event.preventDefault?.();
    const row = { id: id(), window, name, state: "failed", reason, received: 0, total: 0, risky: false, path: null };
    rows.set(row.id, row);
    try { item?.cancel?.(); } catch { /* it is gone */ }
    trim(window);
    changed(window);
  };
  const onDownload = (event, item, contents) => {
    const window = ownerOf(contents);
    const name = safeFileName(item.getFilename?.());
    // Not admitted (an agent's tab, an unknown page, no input of the person, a hidden panel): nothing is saved.
    if (!window) { event.preventDefault?.(); return; }
    let target;
    try {
      const folder = directory();
      fsApi.mkdirSync(folder, { recursive: true });
      target = reserveName(folder, name, { fsApi });
    } catch { refuse(event, item, window, name, "folder"); return; }
    item.setSavePath(target);
    const row = { id: id(), window, name: path.basename(target), state: "progressing", reason: null, received: 0,
      total: Math.max(0, Number(item.getTotalBytes?.()) || 0), risky: isRiskyName(name), path: target };
    rows.set(row.id, row);
    items.set(row.id, item);
    trim(window);
    changed(window);
    item.on("updated", (_event, state) => {
      if (row.state !== "progressing") return;
      row.received = Math.max(0, Number(item.getReceivedBytes?.()) || 0);
      row.total = Math.max(0, Number(item.getTotalBytes?.()) || 0);
      if (state === "interrupted") row.reason = "interrupted";
      changed(window);
    });
    item.on("done", (_event, state) => {
      items.delete(row.id);
      if (row.state === "cancelled") { dropPlaceholder(row); marked(row); changed(window); return; }
      const safe = marked(row);
      if (state === "completed" && !safe) fail(row, "interrupted");
      else if (state === "completed") {
        row.state = "completed";
        row.received = Math.max(0, Number(item.getReceivedBytes?.()) || row.received);
        row.total = row.received || row.total;
        changed(window);
      } else if (state === "cancelled") {
        row.state = "cancelled";
        dropPlaceholder(row);
        changed(window);
      } else fail(row, "interrupted");
    });
  };
  const own = (window, key) => {
    const row = rows.get(key);
    if (!row || row.window !== window) throw new Error("Unknown download.");
    return row;
  };
  return {
    onDownload,
    /** The rows of one window for its panel: never a path, never an address. */
    list: (window) => forWindow(window).map(({ id: key, name, state, reason, received, total, risky }) =>
      ({ id: key, name, state, reason, received, total, risky })),
    cancel(window, key) {
      const row = own(window, key);
      if (row.state !== "progressing") return;
      row.state = "cancelled";
      try { items.get(key)?.cancel(); } catch { /* done meanwhile */ }
      dropPlaceholder(row);
      changed(window);
    },
    /** Shows the saved file in the file manager; it never opens it. */
    show(window, key) {
      const row = own(window, key);
      if (row.state !== "completed" || !row.path) throw new Error("Unknown download.");
      reveal(row.path);
    },
    dismiss(window, key) {
      const row = own(window, key);
      if (row.state === "progressing") return;
      rows.delete(key);
      changed(window);
    },
    /** At quit or when a window goes: running downloads stop, and their placeholder files go. */
    cancelAll(window) {
      for (const row of forWindow(window)) {
        if (row.state === "progressing") {
          row.state = "cancelled";
          try { items.get(row.id)?.cancel(); } catch { /* gone */ }
          dropPlaceholder(row);
        }
        if (window) rows.delete(row.id);
      }
    },
  };
}
