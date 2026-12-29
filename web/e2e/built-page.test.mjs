import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { test } from "vitest";
import { builtPage } from "./built-page.mjs";

const kept = () => readdirSync(tmpdir()).filter((name) => name.startsWith("hz-journey-"));

test("a built page is the app as in development, in a few files, and leaves nothing behind", async () => {
  const [before, environment] = [new Set(kept()), process.env.NODE_ENV];
  const { base, close } = await builtPage("crew");
  const made = kept().filter((name) => !before.has(name));
  try {
    assert.equal(process.env.NODE_ENV, environment);
    const page = await (await fetch(`${base}/e2e/crew.html`)).text();
    const [, script] = page.match(/<script type="module"[^>]* src="([^"]+)"/);
    const code = await (await fetch(base + script)).text();
    // React's own warnings and what the app says only while it is made are both in it.
    assert.match(code, /Each child in a list should have a unique/);
    assert.match(code, /react-dom-client\.development/);
    assert.match(code, /draws outlined; use/);
  } finally {
    await close();
  }
  assert.ok(made.length > 0);
  assert.deepEqual(
    kept().filter((name) => made.includes(name)),
    [],
  );
});
