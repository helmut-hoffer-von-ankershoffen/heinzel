import assert from "node:assert/strict";
import { test } from "vitest";
import { routes, row, TARGET } from "./layout-audit.mjs";

test("the audit visits every static route of the router, not parameterised ones", () => {
  const source = `const r = [{ path: "doctor" }, { path: "chat/:id" }, { path: "*" }, { path: "settings" }];`;
  assert.deepEqual(routes(source), ["/", "/doctor", "/settings"]);
});

const clean = { duplicateTitles: [], smallTargets: [], emptyChrome: [], emptyBand: 0, offScale: [] };

test("a screen with no finding is ok", () => {
  assert.equal(row("/doctor", "phone", clean), "| `/doctor` | phone | ok |");
});

test("each finding names the README check it breaks, in one cell", () => {
  const found = { ...clean, duplicateTitles: ["Doctor"], emptyBand: 240, smallTargets: ["Close"] };
  assert.equal(
    row("/doctor", "phone", found),
    `| \`/doctor\` | phone | duplicate title: Doctor; empty band 240px; targets < ${TARGET}px: Close |`,
  );
});
