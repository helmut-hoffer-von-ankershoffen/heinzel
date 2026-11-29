import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "vitest";
import { reportRestyles } from "./chat-ready.mjs";

test("a passing driver adds one job summary line with how often the WebKit restyle nudge fired (q1is)", () => {
  const summary = join(mkdtempSync(join(tmpdir(), "chat-ready-")), "summary.md");
  writeFileSync(summary, "");
  reportRestyles({ checked: 3, restyled: 1 }, summary, "connected-read.mjs");
  assert.equal(readFileSync(summary, "utf8"), "WebKit select restyle nudge: 1 of 3 checked in connected-read.mjs\n");
});

test("a driver that checked no select, or runs outside CI, writes nothing", () => {
  const summary = join(mkdtempSync(join(tmpdir(), "chat-ready-")), "summary.md");
  writeFileSync(summary, "");
  reportRestyles({ checked: 0, restyled: 0 }, summary, "web-chat.mjs");
  reportRestyles({ checked: 2, restyled: 0 }, undefined, "web-chat.mjs");
  assert.equal(readFileSync(summary, "utf8"), "");
});
