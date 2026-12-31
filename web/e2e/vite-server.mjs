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

/** Start a private Vite server and finish preparing the fixture before returning it to a walk. */
export async function journeyServer(page, options) {
  return listenForJourney(await createServer(journeyOptions(page, options)), page);
}

export async function listenForJourney(server, page) {
  try {
    await server.listen();
    if (page) await warmJourney(server, new URL(`/e2e/${page}.html`, server.resolvedUrls.local[0]));
    return server;
  } catch (error) {
    await server.close();
    throw error;
  }
}

/** Prepare the HTML, its companion TSX entry, and the dependencies that Vite's crawl found. */
export async function warmJourney(server, url, request = fetch) {
  const page = await request(url);
  if (!page.ok) throw new Error(`Could not prepare ${url}: HTTP ${page.status}`);
  await page.text();

  const client = server.environments.client;
  const entry = url.pathname.replace(/\.html$/, ".tsx");
  if (!(await client.transformRequest(entry))) throw new Error(`Could not transform the journey entry ${entry}`);
  await client.waitForRequestsIdle();

  // Idle counts the static crawl, while Vite can still be writing optimized packages. Loading those modules waits
  // for their generated files, including on a runner that can serve the HTML long before the scripts are ready.
  const optimized = [...client.moduleGraph.urlToModuleMap.keys()].filter((path) =>
    client.depsOptimizer?.isOptimizedDepUrl(path),
  );
  await Promise.all(optimized.map((path) => client.transformRequest(path)));
}
