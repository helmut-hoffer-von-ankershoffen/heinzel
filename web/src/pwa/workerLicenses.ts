// The licenses of what a worker bundles: Vite's own list (`build.license`) reads the page's modules only. Mermaid is
// the one library in a worker (src/components/diagram); its packages share one license, and what it took from others
// stands in its notices. Node only: vite.config.ts uses it.
import { readFileSync, realpathSync } from "node:fs";
import { join } from "node:path";
import type { Plugin } from "vite";

const HOME = join(import.meta.dirname, "../../node_modules/mermaid");

/** Mermaid's part of `licenses.md`. */
export function mermaidLicenses(): string {
  const home = realpathSync(HOME);
  const read = (...path: string[]) => readFileSync(join(home, ...path), "utf8").trim();
  const { version, license } = JSON.parse(read("package.json")) as { version: string; license: string };
  const notices = [read("THIRD_PARTY_NOTICES"), read("..", "@mermaid-js", "core", "THIRD_PARTY_NOTICES")];
  return `\n## mermaid and its @mermaid-js packages - ${version} (${license})\n\n${[read("LICENSE"), ...notices].join("\n\n")}\n`;
}

/** The Vite plugin: writes them behind the page's own; without a list to add to, the build fails. */
export function workerLicenses(fileName: string): Plugin {
  return {
    name: "hz-worker-licenses",
    apply: "build",
    enforce: "post",
    generateBundle: {
      order: "post",
      handler(_, bundle) {
        const list = bundle[fileName];
        if (list?.type !== "asset") this.error(`${fileName} is not there to add the worker's licenses to`);
        list.source = `${typeof list.source === "string" ? list.source : new TextDecoder().decode(list.source)}${mermaidLicenses()}`;
      },
    },
  };
}
