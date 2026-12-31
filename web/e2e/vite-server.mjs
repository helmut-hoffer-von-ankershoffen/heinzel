// One Vite server per browser journey, each with its own dependency cache. CI starts several journeys in parallel;
// on one shared cold cache (node_modules/.vite) a server that re-optimizes outdates the others' dependencies, and
// their pages then answer "504 Outdated Optimize Dep".
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createServer } from "vite";

/** A fresh, private dependency cache directory for one Vite server. */
export const privateCacheDir = () => mkdtempSync(join(tmpdir(), "vite-e2e-"));

/** What the app loads late is ready from the start: Vite would reload a page in the middle of a walk for it. */
const LATE = [
  "@dagrejs/dagre",
  "@xterm/addon-fit",
  "@xterm/xterm",
  "@xyflow/react",
  "elkjs/lib/elk.bundled.js",
  "react-router/dom",
];

/** The Vite options of the journey whose harness page is `e2e/<page>.html`, scanned before the first request. */
export function journeyOptions(page, options = {}) {
  return {
    ...options,
    cacheDir: privateCacheDir(),
    optimizeDeps: { include: LATE, ...options.optimizeDeps, entries: [`e2e/${page}.html`] },
    server: { host: "127.0.0.1", port: 0, strictPort: false, ...options.server },
  };
}

/** A Vite server (not yet listening) for the journey of `e2e/<page>.html`. */
export const journeyServer = (page, options) => createServer(journeyOptions(page, options));

/** The first HTTP request starts Vite's crawl. Finish it before timing the browser's own navigation. */
export async function warmJourney(server, url, request = fetch) {
  const page = await request(url);
  if (!page.ok) throw new Error(`Could not prepare ${url}: HTTP ${page.status}`);
  await page.text();
  await server.environments.client.waitForRequestsIdle();
}
