// The page's scripts and styles, packed once by the build with Brotli: `compressed/<name>.br` beside `assets/`, which
// the web head sends to every browser that takes it (src/heinzel/heads/web/_packed.py). Nothing is packed per request,
// and `assets/` holds only the files the page's own check names (`/api/frontend`).
// Node only: vite.config.ts uses it.
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { brotliCompressSync, brotliDecompressSync, constants } from "node:zlib";
import type { Plugin } from "vite";

export const FOLDER = "compressed";
/** Smaller than one network packet: packing it saves no time. scripts/web_build.py knows the same number. */
const LEAST = 1024;
/** Fixed, so two builds of one commit write the same bytes. */
const QUALITY = constants.BROTLI_MAX_QUALITY;

/** The names in `outDir` that must have a packed file: pictures and fonts are packed already. */
function packable(outDir: string): string[] {
  const folder = join(outDir, "assets");
  return readdirSync(folder)
    .filter((name) => /\.(js|css)$/.test(name) && readFileSync(join(folder, name)).length >= LEAST)
    .sort();
}

/** Fail unless the packed files are exactly those of `outDir`'s scripts and styles, each unpacking to its original. */
export function checkPacked(outDir: string): void {
  const names = packable(outDir);
  const found = readdirSync(join(outDir, FOLDER)).sort();
  if (found.join() !== names.map((name) => `${name}.br`).join()) {
    throw new Error(`${FOLDER}/ holds ${found.join(", ") || "nothing"}, not one file for each of ${names.join(", ")}`);
  }
  for (const name of names) {
    const plain = readFileSync(join(outDir, "assets", name));
    let unpacked: Buffer | null = null;
    try {
      unpacked = brotliDecompressSync(readFileSync(join(outDir, FOLDER, `${name}.br`)));
    } catch {
      // Not Brotli, or cut short: the same fault as other content.
    }
    if (!unpacked?.equals(plain)) throw new Error(`${FOLDER}/${name}.br does not unpack to assets/${name}`);
  }
}

/** Pack the scripts and styles of `outDir`, read them back and check them; the names packed. */
export function packAssets(outDir: string): string[] {
  const names = packable(outDir);
  mkdirSync(join(outDir, FOLDER), { recursive: true });
  for (const name of names) {
    const plain = readFileSync(join(outDir, "assets", name));
    const params = { [constants.BROTLI_PARAM_QUALITY]: QUALITY, [constants.BROTLI_PARAM_SIZE_HINT]: plain.length };
    writeFileSync(join(outDir, FOLDER, `${name}.br`), brotliCompressSync(plain, { params }));
  }
  checkPacked(outDir);
  return names;
}

/** The Vite plugin: packs once the build has written every file; a fault fails the build. */
export function packedAssets(): Plugin {
  let outDir = "";
  return {
    name: "hz-packed-assets",
    apply: "build",
    configResolved(config) {
      outDir = resolve(config.root, config.build.outDir);
    },
    closeBundle() {
      const names = packAssets(outDir);
      this.info?.(`web.assets.packed count=${names.length}`);
    },
  };
}
