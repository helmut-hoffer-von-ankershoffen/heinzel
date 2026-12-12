import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { EventEmitter } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { createDownloads, isRiskyName, quarantine, reserveName, safeFileName } from "../src/browser-downloads.js";

const WINDOW = {};
function setup(extra = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hz-dl-"));
  const folder = path.join(dir, "Downloads");
  const revealed = [], changes = [];
  const downloads = createDownloads({ directory: () => folder, reveal: (file) => revealed.push(file), ownerOf: () => WINDOW,
    changed: () => changes.push(1), ...extra });
  return { dir, folder, revealed, changes, downloads };
}
function item(name, total = 100) {
  const it = Object.assign(new EventEmitter(), { received: 0, cancelled: false });
  Object.assign(it, { getFilename: () => name, getTotalBytes: () => total, getReceivedBytes: () => it.received,
    setSavePath: (file) => { it.savePath = file; }, cancel: () => { it.cancelled = true; it.emit("done", {}, "cancelled"); } });
  return it;
}
const start = (f, it) => { const event = { prevented: false, preventDefault() { this.prevented = true; } }; f.downloads.onDownload(event, it, {}); return event; };

test("file names cannot escape, hide or carry control characters", () => {
  assert.equal(safeFileName("../../etc/passwd"), "passwd");
  assert.equal(safeFileName("..\\..\\x.txt"), "x.txt");
  assert.equal(safeFileName(".bashrc"), "bashrc");
  assert.equal(safeFileName("a\u0000b\u202e.txt"), "a_b_.txt");
  assert.equal(safeFileName(""), "download");
  assert.ok(safeFileName("x".repeat(500) + ".pdf").length <= 120);
  assert.ok(safeFileName("x".repeat(500) + ".pdf").endsWith(".pdf"));
  assert.equal(safeFileName("a.txt. . "), "a.txt");
  assert.equal(safeFileName("x".repeat(119) + " yz"), "x".repeat(119));
  const wide = safeFileName("\u6f22".repeat(200) + ".pdf");
  assert.ok(Buffer.byteLength(wide) <= 200 && wide.endsWith(".pdf"));
  assert.ok(safeFileName("\u{1f600}".repeat(200)).isWellFormed());
});

test("programs, scripts and installers are flagged risky", () => {
  for (const name of ["a.exe", "b.app", "c.pkg", "d.dmg", "e.sh", "f.command", "g.pdf.exe", "H.SCPT"]) assert.equal(isRiskyName(name), true, name);
  for (const name of ["a.pdf", "b.txt", "exe", "c.zip"]) assert.equal(isRiskyName(name), false, name);
});

test("a name that exists gets the next free number, and two downloads never share one", () => {
  const f = setup();
  fs.mkdirSync(f.folder);
  const a = reserveName(f.folder, "report.pdf"), b = reserveName(f.folder, "report.pdf"), c = reserveName(f.folder, "report.pdf");
  assert.deepEqual([a, b, c].map((p) => path.basename(p)), ["report.pdf", "report (1).pdf", "report (2).pdf"]);
});

test("a download is saved to the Downloads folder, shown with progress, and finishes with Show in Finder", () => {
  const f = setup(), it = item("data.csv");
  const event = start(f, it);
  assert.equal(event.prevented, false);
  assert.equal(path.dirname(it.savePath), f.folder);
  let [row] = f.downloads.list(WINDOW);
  assert.deepEqual([row.name, row.state, row.total, row.risky], ["data.csv", "progressing", 100, false]);
  it.received = 40; it.emit("updated", {}, "progressing");
  assert.equal(f.downloads.list(WINDOW)[0].received, 40);
  fs.writeFileSync(it.savePath, "x");
  it.received = 100; it.emit("done", {}, "completed");
  [row] = f.downloads.list(WINDOW);
  assert.equal(row.state, "completed");
  assert.ok(!("path" in row));
  f.downloads.show(WINDOW, row.id);
  assert.deepEqual(f.revealed, [it.savePath]);
  assert.ok(f.changes.length >= 3);
  f.downloads.dismiss(WINDOW, row.id);
  assert.deepEqual(f.downloads.list(WINDOW), []);
});

test("an interrupted download is a failed row with a reason and leaves no empty file", () => {
  const f = setup(), it = item("big.zip");
  start(f, it);
  it.emit("done", {}, "interrupted");
  const [row] = f.downloads.list(WINDOW);
  assert.deepEqual([row.state, row.reason], ["failed", "interrupted"]);
  assert.equal(fs.existsSync(it.savePath), false);
  assert.throws(() => f.downloads.show(WINDOW, row.id), /Unknown download/);
});

test("cancel stops a running download, keeps its row as cancelled and removes the placeholder", () => {
  const f = setup(), it = item("a.iso");
  start(f, it);
  const [row] = f.downloads.list(WINDOW);
  f.downloads.cancel(WINDOW, row.id);
  assert.equal(it.cancelled, true);
  assert.equal(f.downloads.list(WINDOW)[0].state, "cancelled");
  assert.equal(fs.existsSync(it.savePath), false);
});

test("an unwritable folder is refused with a visible failed row, never silently", () => {
  const blocker = setup();
  fs.writeFileSync(blocker.folder, "a file where the folder should be");
  const it = item("x.txt");
  const event = start(blocker, it);
  assert.equal(event.prevented, true);
  assert.equal(it.cancelled, true);
  assert.deepEqual(blocker.downloads.list(WINDOW).map((r) => [r.state, r.reason]), [["failed", "folder"]]);
});

test("executables are saved with a warning and offer only Show in Finder: nothing is ever opened", () => {
  const f = setup(), it = item("setup.pkg");
  start(f, it);
  assert.equal(f.downloads.list(WINDOW)[0].risky, true);
  assert.deepEqual(Object.keys(f.downloads).sort(), ["cancel", "cancelAll", "dismiss", "list", "onDownload", "show"]);
});

test("a row belongs to its window; another window cannot cancel, show or dismiss it", () => {
  const f = setup(), it = item("a.txt");
  start(f, it);
  const [row] = f.downloads.list(WINDOW);
  for (const act of ["cancel", "show", "dismiss"]) assert.throws(() => f.downloads[act]({}, row.id), /Unknown download/);
});

test("closing the window cancels running downloads", () => {
  const f = setup(), it = item("a.txt");
  start(f, it);
  f.downloads.cancelAll(WINDOW);
  assert.equal(it.cancelled, true);
  assert.deepEqual(f.downloads.list(WINDOW), []);
});

test("a download with no window to show it in is stopped, not saved", () => {
  const f = setup({ ownerOf: () => null }), it = item("a.txt");
  assert.equal(start(f, it).prevented, true);
});

test("a saved file carries the macOS quarantine flag", { skip: process.platform !== "darwin" }, () => {
  const f = setup(), it = item("run.command");
  start(f, it);
  fs.writeFileSync(it.savePath, "x");
  it.emit("done", {}, "completed");
  const flag = execFileSync("/usr/bin/xattr", ["-p", "com.apple.quarantine", it.savePath], { encoding: "utf8" });
  assert.match(flag, /^0083;[0-9a-f]+;Heinzel;/);
});

test("a file that cannot be quarantined does not stay, and other systems need no mark", () => {
  const f = setup({ mark: () => { throw new Error("no xattr"); } }), it = item("run.command");
  start(f, it);
  fs.writeFileSync(it.savePath, "x");
  it.emit("done", {}, "completed");
  assert.equal(f.downloads.list(WINDOW)[0].state, "failed");
  assert.equal(fs.existsSync(it.savePath), false);
  quarantine("/nowhere", { platform: "linux", run: () => assert.fail("no command off macOS") });
});
