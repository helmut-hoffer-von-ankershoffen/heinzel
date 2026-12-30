/// <reference types="vitest/config" />
// The web head's build (ADR 0039). `make web-build` writes the app into the Python package, which `hz ui` serves;
// `make web-dev` runs Vite in front of the web head's API, proxying /api so the browser stays on one origin.
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { packedAssets } from "./src/pwa/packed.ts";
import { shellBuild } from "./src/pwa/shellBuild.ts";
import { workerLicenses } from "./src/pwa/workerLicenses.ts";

const api = process.env.HZ_API_PORT;
// `make mac-dev WEB=vite` serves the Mac app, which accepts a local workspace at 127.0.0.1 only, and names that origin.
const vite = process.env.HZ_VITE_ORIGIN ?? "http://localhost:5173";

const LICENSES = "licenses.md";

export default defineConfig({
  // shellBuild stamps public/sw.js with the build's id: a new build is a new worker with a fresh shell cache.
  // packedAssets packs the scripts and styles once, for hz to send to a phone far away.
  plugins: [react(), tailwindcss(), workerLicenses(LICENSES), shellBuild(), packedAssets()],
  // Mermaid runs in a worker (src/components/diagram) and is one file: hz checks at most 128 of them after an update
  // (heads/web/_updates.py), and Mermaid alone would come in 200.
  worker: { format: "es", rolldownOptions: { output: { codeSplitting: false } } },
  resolve: { alias: { "@": new URL("./src", import.meta.url).pathname } },
  build: {
    outDir: "../src/heinzel/heads/web/static",
    emptyOutDir: true,
    // No inline modulepreload polyfill: the CSP allows scripts from this origin only.
    modulePreload: { polyfill: false },
    assetsInlineLimit: 0,
    chunkSizeWarningLimit: 1024,
    // The licenses of what the app bundles, served next to it: MIT and EPL-2.0 (elkjs) both ask for their notices.
    license: { fileName: LICENSES },
    // An icon that two parts of the app show would come as a file of its own, each a few hundred bytes, and so would
    // the way every part changes the address (it brings the router along). One file holds them, for hz checks at most
    // 128 files after an update (tests/e2e/web_diagrams_test.py).
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            {
              name: "shared",
              // Contributions reads the face when it builds the icon map. Keep it with the other icons,
              // outside the controls which import that map themselves.
              test: /node_modules[\\/]lucide-react|(?:src[\\/](?:lib[\\/]address\.ts|components[\\/]HeinzelFace\.tsx)$)/,
              minShareCount: 2,
            },
            // Tiny shared controls and helpers would each cost a file. Keep lazy pages separate.
            {
              name: "controls",
              test: /[\\/]src[\\/](lib|components|chat[\\/](add|at))[\\/]/,
              minShareCount: 2,
              maxModuleSize: 4800,
              includeDependenciesRecursively: false,
            },
          ],
        },
      },
    },
  },
  server: api
    ? {
        proxy: {
          ...Object.fromEntries(
            ["/plugin-assets", "/plugin-icons", "/plugin-sdk"].map((path) => [
              path,
              {
                target: `http://127.0.0.1:${api}`,
                changeOrigin: true,
                headers: { origin: `http://127.0.0.1:${api}` },
              },
            ]),
          ),
          // Fonts a theme ships (ADR 0044) are served by the web head outside /api, without a token.
          "/theme-fonts": {
            target: `http://127.0.0.1:${api}`,
            changeOrigin: true,
            headers: { origin: `http://127.0.0.1:${api}` },
          },
          // Logos a theme ships, the same way.
          "/theme-assets": {
            target: `http://127.0.0.1:${api}`,
            changeOrigin: true,
            headers: { origin: `http://127.0.0.1:${api}` },
          },
          "/api": {
            target: `http://127.0.0.1:${api}`,
            changeOrigin: true,
            // The terminal is a WebSocket under /api; Vite rewrites its Origin only with this, like the requests'.
            ws: true,
            rewriteWsOrigin: true,
            // The web head refuses another Origin; to the browser, Vite's page and the API are one origin. The proxy
            // rewrites Origin for Vite's own page only, and refuses what another site sends, as the web head would.
            headers: { origin: `http://127.0.0.1:${api}` },
            // `bypass` doesn't see WebSocket upgrades: refuse another site's before its Origin is rewritten.
            configure: (proxy) => {
              proxy.on("proxyReqWs", (_request, incoming, socket) => {
                const origin = incoming.headers.origin;
                if (origin !== vite) socket.destroy();
              });
            },
            bypass: (request) => {
              const origin = request.headers.origin;
              const site = request.headers["sec-fetch-site"];
              if ((origin && origin !== vite) || site === "cross-site" || site === "same-site") return false;
              return undefined;
            },
          },
        },
      }
    : undefined,
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}", "e2e/**/*.test.mjs"],
    css: false,
    // Only stops a hang: several builds running at once (agents, CI neighbours) can starve a jsdom render of CPU, and a
    // test cut off half-way runs on into the next ones. src/test/budget.ts fails a slow test at 20 s, stalls left out.
    testTimeout: 60_000,
    hookTimeout: 60_000,
  },
});
