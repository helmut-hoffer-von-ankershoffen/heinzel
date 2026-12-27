// The page a Heinzel's page runs in, with its own policy, inside a page that plays the app: for the walk over the kit.
import { readFileSync } from "node:fs";
import { createServer } from "node:http";

const file = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const css = file("../src/index.css");
/** The default theme, as the app has it in `index.css`. */
export function defaults(dark) {
  const block = (from) => css.slice(css.indexOf(from), css.indexOf("\n}", css.indexOf(from)));
  const read = (text) =>
    Object.fromEntries([...text.matchAll(/^\s*(--[\w-]+):\s*([^;]+);/gm)].map(([, name, value]) => [name, value]));
  return { ...read(block("@theme {")), ...(dark ? read(block("\n.dark {")) : {}) };
}
/** A theme of a plugin as the app sets it (ThemeTokens.tsx). */
export const themed = (theme, dark) => ({
  ...Object.fromEntries(
    Object.entries(theme[dark ? "dark" : "light"]).map(([name, value]) => [
      `--color-${name.replaceAll("_", "-")}`,
      value,
    ]),
  ),
  "--font-sans": theme.font_sans,
  "--font-mono": theme.font_mono,
  "--text-ui": theme.font_size,
  "--text-ui-sm": theme.font_size_small,
  "--radius-lg": theme.radius_control,
  "--radius-xl": theme.radius,
});
/** What `look()` in MadePage.tsx gives the frame of a theme's variables. */
export function look(theme, dark) {
  const names = [...file("../src/heinzel/made/MadePage.tsx").matchAll(/^ {2}"(--[\w-]+)": "(--[\w-]+)",$/gm)];
  return {
    ...Object.fromEntries(names.flatMap(([, ours, theirs]) => (theme[theirs] ? [[ours, theme[theirs]]] : []))),
    scheme: dark ? "dark" : "light",
  };
}

const APP = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<style>body{margin:0;padding:12px;font:15px system-ui}iframe{display:block;width:100%;border:0;height:48px}
main{max-width:46rem;margin:auto;border:1px solid var(--line);border-radius:12px;padding:12px;background:var(--card)}</style>
<main><iframe src="/made-frame.html" title="Page" sandbox="allow-scripts"></iframe></main>
<script>
  const frame = document.querySelector("iframe");
  window.said = [];
  let line = null;
  addEventListener("message", ({ source, data, ports }) => {
    if (source !== frame.contentWindow) return;
    if (data.kind === "ready") line = ports[0];
    said.push(data);
    if (data.kind === "height") frame.style.height = Math.min(2000, data.value) + "px";
  });
  window.tell = (message) => {
    for (const [name, value] of Object.entries(message.look ?? {})) document.documentElement.style.setProperty(name, value);
    if (message.look) frame.style.colorScheme = message.look.scheme;
    if (message.look) document.body.style.background = message.look.ground ?? "";
    line.postMessage({ made: 1, ...message });
  };
</script>`;

/** The frame's policy, as `_made_frame.py` has it at this moment. */
function policy() {
  const hashes = [...file("../../src/heinzel/heads/web/_made_frame.py").matchAll(/"('sha256-[^"]+')"/g)].map(
    ([, one]) => one,
  );
  return `sandbox allow-scripts; default-src 'none'; script-src ${hashes.join(" ")}; worker-src blob:; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'`;
}

/** A server on this Mac alone; `close` ends it. */
export async function stand() {
  const server = createServer(({ url }, answer) => {
    const framed = url === "/made-frame.html";
    answer.setHeader("content-type", "text/html; charset=utf-8");
    if (framed) answer.setHeader("content-security-policy", policy());
    answer.end(framed ? file("../public/made-frame.html") : APP);
  });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  return { url: `http://127.0.0.1:${server.address().port}/`, close: () => server.close() };
}

/** Shows a page in the stand and gives back the frame it stands in. */
export async function shown(page, url, { html, script, data, look: given }) {
  await page.goto(new URL("/e2e/made-kit-stand.html", url).href); // the stand's own page, whatever it is called
  await page.waitForFunction(() => window.said.some(({ kind }) => kind === "ready"));
  await page.evaluate((message) => window.tell(message), {
    kind: "start",
    html,
    script,
    data,
    look: given,
  });
  await page.waitForFunction(() => window.said.some(({ kind }) => kind === "height"));
  await page.waitForTimeout(250);
  return page.frame({ url: /made-frame/ });
}
