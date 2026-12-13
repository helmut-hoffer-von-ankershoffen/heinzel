import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "vitest";
import { checkUntilKept, reportRestyles } from "./chat-ready.mjs";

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

function fakeBox(dropFirst) {
  let checked = false;
  let presses = 0;
  return {
    presses: () => presses,
    box: {
      isChecked: async () => checked,
      check: async () => {
        presses++;
        checked = presses > dropFirst;
        if (!checked) throw new Error("locator.check: Clicking the checkbox did not change its state\nCall log");
      },
    },
    unlocks: { waitFor: async () => {}, isEnabled: async () => checked },
  };
}

test("a press that a re-render undid is repeated until the box stays checked (lswla)", async () => {
  const f = fakeBox(2);
  await checkUntilKept(f.box, f.unlocks);
  assert.equal(f.presses(), 3);
});

test("a box that never stays checked fails with the last reason (lswla)", async () => {
  const f = fakeBox(Number.POSITIVE_INFINITY);
  await assert.rejects(checkUntilKept(f.box, f.unlocks, { timeout: 50 }), /did not stay checked: locator.check/);
});
