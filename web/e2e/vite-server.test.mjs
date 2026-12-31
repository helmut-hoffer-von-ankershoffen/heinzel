import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "vitest";
import { journeyOptions, warmJourney } from "./vite-server.mjs";

const here = join(process.cwd(), "e2e"); // vitest runs from web/

test("each journey server gets its own dependency cache and scans its own page first", () => {
  const first = journeyOptions("avatar-tilt");
  const second = journeyOptions("item-policy", { server: { port: 0 } });
  assert.notEqual(first.cacheDir, second.cacheDir);
  assert.ok(first.cacheDir.startsWith(join(tmpdir(), "vite-e2e-")));
  assert.deepEqual(first.optimizeDeps.entries, ["e2e/avatar-tilt.html"]);
  assert.deepEqual(second.server, { host: "127.0.0.1", port: 0, strictPort: false });
});

test("no browser journey starts Vite on the shared dependency cache", () => {
  const drivers = readdirSync(here).filter((name) => name.endsWith(".mjs") && !name.endsWith(".test.mjs"));
  const shared = drivers.filter((name) => {
    if (name === "vite-server.mjs") return false;
    const text = readFileSync(join(here, name), "utf8");
    return /import \{[^}]*\bcreateServer\b[^}]*\} from "vite"/.test(text) && !/\bcacheDir:/.test(text);
  });
  assert.deepEqual(shared, []);
});

test("the browser starts only after the first page and its imports are ready", async () => {
  const order = [];
  const finish = async (name) => {
    await new Promise((resolve) => setImmediate(resolve));
    order.push(name);
  };
  const server = { environments: { client: { waitForRequestsIdle: () => finish("imports") } } };
  const path = "/e2e/cards-follow.html";
  await warmJourney(server, path, async (url) => {
    order.push(url);
    return { ok: true, text: () => finish("page") };
  });
  assert.deepEqual(order, [path, "page", "imports"]);
  await assert.rejects(
    warmJourney(server, path, async () => ({ ok: false, status: 503 })),
    /HTTP 503/,
  );
});
