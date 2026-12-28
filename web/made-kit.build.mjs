// Writes the kit (src/made-kit) into the page a Heinzel's page is shown in, public/made-frame.html, and the hashes of
// that page's scripts into its policy, src/heinzel/heads/web/_made_frame.py. `--check` only says whether they are fresh.
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { build } from "vite";

const here = (path) => new URL(path, import.meta.url);
const [PAGE, POLICY] = [here("public/made-frame.html"), here("../src/heinzel/heads/web/_made_frame.py")];
const built = await build({
  configFile: false,
  logLevel: "error",
  build: {
    write: false,
    target: "es2023",
    lib: { entry: here("src/made-kit/index.ts").pathname, name: "kit", formats: ["iife"] },
  },
});
const script = built[0].output[0].code.trim();
if (/<\/(script|style)/i.test(script)) throw new Error("the kit would end its own script");
if (/[ \t]$/m.test(script)) throw new Error("a line of the kit ends with a space, which a hook would take away");
const style = readFileSync(here("src/made-kit/kit.css"), "utf8").trim();
// What is linted is the source in src/made-kit; this is what the build made of it.
const NOT_LINTED = "// biome-ignore-all lint: written by made-kit.build.mjs from src/made-kit, which is linted";
const pages = {
  style: `<style>\n${style}\n</style>`,
  script: `<script>\n${NOT_LINTED}\n${script}\n</script>`,
};
const old = readFileSync(PAGE, "utf8");
let page = old;
for (const [name, text] of Object.entries(pages)) {
  const mark = new RegExp(`(<!-- kit ${name}: [^\\n]*-->\\n)[\\s\\S]*?(\\n<!-- end of the kit's ${name} -->)`);
  if (!mark.test(page)) throw new Error(`made-frame.html has no place for the kit's ${name}`);
  page = page.replace(mark, (_, before, after) => before + text + after);
}
const hashes = [...page.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(
  ([, text]) => `'sha256-${createHash("sha256").update(text).digest("base64")}'`,
);
const python = readFileSync(POLICY, "utf8");
const lines = `SCRIPTS: Final = (\n${hashes.map((hash) => `    "${hash}",\n`).join("")})`;
const policy = python.replace(/SCRIPTS: Final = \([^)]*\)/, () => lines);
if (process.argv.includes("--check")) {
  if (page !== old || policy !== python) {
    console.error("The kit has changed: run `node made-kit.build.mjs` in web/.");
    process.exit(1);
  }
} else {
  writeFileSync(PAGE, page);
  writeFileSync(POLICY, policy);
}
console.log(`the kit: ${(gzipSync(style + script).length / 1024).toFixed(1)} kB packed, ${hashes.length} scripts`);
