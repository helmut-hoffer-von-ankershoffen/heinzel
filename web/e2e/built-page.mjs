// A journey's harness page, built once and served as files, for a journey that opens its page many times.
//
// Vite's dev server hands every fresh browser context each module of the app as a request of its own, and reloads the
// page in the middle of a walk when a file it watches is touched. Built, the page is a few files that stay as they are.
// It is still the app as in development: React's own checks and the app's (`import.meta.env.DEV`) stay on.
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { build, preview } from "vite";

/** Build `e2e/<page>.html` and serve it: its address, and what ends the server and removes the files. */
export async function builtPage(page) {
  const outDir = mkdtempSync(join(tmpdir(), "hz-journey-"));
  const before = process.env.NODE_ENV;
  process.env.NODE_ENV = "development"; // a build is for production unless this says otherwise
  try {
    await build({
      configFile: false,
      mode: "development",
      logLevel: "error",
      plugins: [react(), tailwindcss()],
      resolve: { alias: { "@": new URL("../src", import.meta.url).pathname } },
      worker: { format: "es" },
      build: {
        outDir,
        emptyOutDir: true,
        minify: false,
        reportCompressedSize: false,
        rolldownOptions: { input: `e2e/${page}.html` },
      },
    });
    const server = await preview({
      configFile: false,
      logLevel: "error",
      build: { outDir },
      preview: { host: "127.0.0.1", port: 0, strictPort: false },
    });
    const close = async () => {
      await server.close();
      rmSync(outDir, { recursive: true, force: true });
    };
    return { base: `http://127.0.0.1:${server.httpServer.address().port}`, close };
  } catch (error) {
    rmSync(outDir, { recursive: true, force: true });
    throw error;
  } finally {
    if (before === undefined) delete process.env.NODE_ENV;
    else process.env.NODE_ENV = before;
  }
}
