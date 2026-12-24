import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { brotliCompressSync, brotliDecompressSync } from "node:zlib";
import { afterEach, expect, it } from "vitest";
import config from "../../vite.config";
import { checkPacked, packAssets } from "./packed";

let dir = "";
afterEach(() => rmSync(dir, { recursive: true, force: true }));

function built(files: Record<string, string>): string {
  dir = mkdtempSync(join(tmpdir(), "hz-packed-"));
  mkdirSync(join(dir, "assets"));
  for (const [name, content] of Object.entries(files)) writeFileSync(join(dir, "assets", name), content);
  return dir;
}

const script = `console.log(${JSON.stringify("Grüße ".repeat(400))});`;

it("packs scripts and styles beside the assets, byte for byte the same once unpacked", () => {
  const outDir = built({ "app-1a.js": script, "app-1a.css": `a{}${" ".repeat(2000)}`, "font-1a.woff2": script });
  expect(packAssets(outDir)).toEqual(["app-1a.css", "app-1a.js"]);
  const packed = readFileSync(join(outDir, "compressed", "app-1a.js.br"));
  expect(brotliDecompressSync(packed).toString()).toBe(script);
  expect(packed.length).toBeLessThan(script.length / 2);
  expect(existsSync(join(outDir, "compressed", "font-1a.woff2.br"))).toBe(false);
  expect(existsSync(join(outDir, "assets", "app-1a.js.br"))).toBe(false); // the page's own check lists that folder
});

it("leaves a file alone that fits into one packet anyway", () => {
  expect(packAssets(built({ "tiny-1a.js": "export {};" }))).toEqual([]);
});

it("gives the same bytes every time, so two builds of one commit make one wheel", () => {
  const outDir = built({ "app-1a.js": script });
  packAssets(outDir);
  const first = readFileSync(join(outDir, "compressed", "app-1a.js.br"));
  packAssets(outDir);
  expect(readFileSync(join(outDir, "compressed", "app-1a.js.br")).equals(first)).toBe(true);
});

it.each([
  ["is missing", (path: string) => rmSync(path), "holds nothing"],
  ["is cut short", (path: string) => writeFileSync(path, readFileSync(path).subarray(0, 20)), "does not unpack"],
  ["is another file", (path: string) => writeFileSync(path, brotliCompressSync("other")), "does not unpack"],
  [
    "has a stranger beside it",
    (path: string) => writeFileSync(path.replace("app", "old"), ""),
    "not one file for each",
  ],
])("stops the build when a packed file %s", (_name, damage, message) => {
  const outDir = built({ "app-1a.js": script });
  packAssets(outDir);
  damage(join(outDir, "compressed", "app-1a.js.br"));
  expect(() => checkPacked(outDir)).toThrow(message);
});

it("belongs to the app's build", () => {
  const names = (config.plugins ?? []).flat(3).map((plugin) => (plugin as { name?: string }).name);
  expect(names).toContain("hz-packed-assets");
});
