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

test("every journey warms a real entry for the page it opens and starts its server once", () => {
  const files = readdirSync(here);
  for (const name of files.filter((file) => file.endsWith(".mjs"))) {
    const source = readFileSync(join(here, name), "utf8");
    for (const [, variable, page] of source.matchAll(/const (\w+) = await journeyServer\("([^"]+)"/g)) {
      assert.ok(files.includes(`${page}.html`), `${name} needs ${page}.html`);
      assert.ok(files.includes(`${page}.tsx`), `${name} needs ${page}.tsx`);
      assert.ok(source.includes(`/e2e/${page}.html`), `${name} warms the wrong page`);
      assert.ok(!source.includes(`${variable}.listen(`), `${name} listens twice`);
    }
  }
});

test("the browser starts only after the entry and its optimized imports are ready", async () => {
  const order = [];
  const finish = async (name) => {
    await new Promise((resolve) => setImmediate(resolve));
    order.push(name);
    return {};
  };
  const entry = "/e2e/cards-follow.tsx";
  const dependency = "/@fs/cache/deps/react.js?v=tag";
  const urlToModuleMap = new Map([[entry, {}]]);
  const client = {
    transformRequest: finish,
    waitForRequestsIdle: async () => {
      await finish("static imports");
      urlToModuleMap.set(dependency, {});
    },
    moduleGraph: { urlToModuleMap },
    depsOptimizer: { isOptimizedDepUrl: (url) => url === dependency },
  };
  const server = { environments: { client } };
  const url = new URL("/e2e/cards-follow.html", "http://127.0.0.1:1234");
  await warmJourney(server, url, async (target) => {
    order.push(target.pathname);
    return { ok: true, text: () => finish("page") };
  });
  assert.deepEqual(order, [url.pathname, "page", entry, "static imports", dependency]);
  await assert.rejects(
    warmJourney(server, url, async () => ({ ok: false, status: 503 })),
    /HTTP 503/,
  );
});
