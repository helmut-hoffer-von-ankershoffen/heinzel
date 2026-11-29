// Content-in-focus audit (design/README.md "Content in focus", bead 8n9): one table row per screen and width.
// Usage: node e2e/layout-audit.mjs URL OUT_DIR [chromium|webkit]. URL is the link `hz ui serve` prints (with its
// #token=); run it against an isolated server, never the owner's. Writes OUT_DIR/<engine>-<width>-<route>.png, and
// OUT_DIR/audit.md: a Markdown table, and prints the same rows as JSON. Findings are evidence, not a gate: the fix
// beads cite the README rule each row breaks.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import ts from "typescript";

const byCodeUnit = (a, b) => (a < b ? -1 : a > b ? 1 : 0); // a bare sort, spelled out: never locale order

export const WIDTHS = [
  { name: "desktop", width: 1440, height: 900, touch: false },
  { name: "tablet", width: 820, height: 1180, touch: true },
  { name: "phone", width: 390, height: 844, touch: true },
];
export const TARGET = 44; // touch targets, README Actions rules
export const BAND = 160; // a blank horizontal band taller than this inside main content is "empty"
const SPACING = new Set([0, 2, 4, 6, 8, 10, 12, 14, 16, 20, 24, 28, 32, 36, 40, 44, 48, 56, 64, 80, 96]); // Tailwind

/** The app's static routes, read from the router like the mobile sweep does, so new screens join the audit. */
export function routes(source) {
  const file = ts.createSourceFile("App.tsx", source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found = new Set(["/"]);
  const visit = (node) => {
    if (ts.isPropertyAssignment(node) && node.name.getText(file) === "path" && ts.isStringLiteral(node.initializer)) {
      const path = node.initializer.text;
      if (!path.includes(":") && !path.includes("*")) found.add(`/${path}`);
    }
    ts.forEachChild(node, visit);
  };
  visit(file);
  return [...found].sort(byCodeUnit);
}

/** Runs in the page: the four findings of one screen, as plain data. */
export function inspect({ target, band, spacing, touch }) {
  const visible = (el) => {
    const box = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    // Screen-reader-only and off-canvas elements (a skip link, a closed drawer) are not on screen.
    const onScreen = box.width > 1 && box.height > 1 && box.right > 0 && box.left < innerWidth && box.bottom > 0;
    return onScreen && style.visibility !== "hidden" && style.display !== "none";
  };
  const text = (el) => (el.textContent ?? "").replace(/\s+/g, " ").trim();
  const titles = [...document.querySelectorAll("h1, h2, [role=heading]")].filter(visible).map(text).filter(Boolean);
  const duplicateTitles = [...new Set(titles.filter((title, index) => titles.indexOf(title) !== index))];
  const main = document.querySelector("main") ?? document.body;
  // Targets in the screen's own content; the shell's (rail, footer) repeat on every screen and get one row.
  const small = (inShell) =>
    touch
      ? [...document.querySelectorAll("button, a[href], [role=button], input, select, [role=tab], [role=switch]")]
          .filter((el) => visible(el) && main.contains(el) !== inShell)
          .filter((el) => {
            const box = el.getBoundingClientRect();
            return Math.min(box.width, box.height) < target;
          })
          .map((el) => el.getAttribute("aria-label") || text(el) || el.tagName.toLowerCase())
      : [];
  const emptyChrome = [...document.querySelectorAll("header, footer, nav, aside, [role=toolbar]")]
    .filter(visible)
    .filter((el) => !text(el) && !el.querySelector("img, svg, button, input, canvas, video, iframe"))
    .map((el) => el.getAttribute("aria-label") || el.tagName.toLowerCase());
  const boxes = [...main.querySelectorAll("*")]
    .filter((el) => el.children.length === 0 && visible(el))
    .map((el) => el.getBoundingClientRect())
    .sort((a, b) => a.top - b.top);
  let bottom = boxes[0]?.bottom ?? 0;
  let emptyBand = 0;
  for (const box of boxes) {
    emptyBand = Math.max(emptyBand, box.top - bottom);
    bottom = Math.max(bottom, box.bottom);
  }
  const offScale = new Set();
  for (const el of [...main.querySelectorAll("*")].filter(visible).slice(0, 400)) {
    const style = getComputedStyle(el);
    for (const value of [style.gap, style.paddingTop, style.paddingLeft, style.marginTop, style.marginBottom]) {
      const px = Number.parseFloat(value);
      // Negative and 1px offsets are border overlaps, not spacing.
      if (Number.isFinite(px) && px > 1 && !spacing.includes(Math.round(px))) offScale.add(Math.round(px));
    }
  }
  return {
    duplicateTitles,
    smallTargets: [...new Set(small(false))].slice(0, 8),
    shellTargets: [...new Set(small(true))],
    emptyChrome,
    emptyBand: emptyBand > band ? Math.round(emptyBand) : 0,
    offScale: [...offScale].sort((a, b) => a - b),
  };
}

const EMPTY = { duplicateTitles: [], smallTargets: [], emptyChrome: [], emptyBand: 0, offScale: [] };

/** One Markdown row; a screen with no finding says "ok". */
export function row(route, width, found) {
  const cells = [
    found.duplicateTitles.length ? `duplicate title: ${found.duplicateTitles.join(", ")}` : "",
    found.emptyBand ? `empty band ${found.emptyBand}px` : "",
    found.offScale.length ? `spacing off scale: ${found.offScale.join(", ")}px` : "",
    found.emptyChrome.length ? `empty chrome: ${found.emptyChrome.join(", ")}` : "",
    found.smallTargets.length ? `targets < ${TARGET}px: ${found.smallTargets.join(", ")}` : "",
  ].filter(Boolean);
  return `| \`${route}\` | ${width} | ${cells.length ? cells.join("; ").replaceAll("|", "\\|") : "ok"} |`;
}

async function main() {
  const [url, out, engine = "chromium"] = process.argv.slice(2);
  if (!url || !out) throw new Error("Usage: node e2e/layout-audit.mjs URL OUT_DIR [chromium|webkit]");
  mkdirSync(out, { recursive: true });
  const browser = await (engine === "webkit" ? webkit : chromium).launch();
  const hash = new URL(url).hash;
  const paths = routes(readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8"));
  const rows = [];
  const lines = ["| Screen | Width | Findings |", "|---|---|---|"];
  try {
    for (const spec of WIDTHS) {
      const context = await browser.newContext({
        viewport: { width: spec.width, height: spec.height },
        hasTouch: spec.touch,
        isMobile: spec.touch && engine !== "webkit",
      });
      const page = await context.newPage();
      // Audit the screens, not the first-run wizard that would cover them.
      await page.addInitScript(() =>
        localStorage.setItem("hz.onboarding", JSON.stringify({ step: "you", visited: [], closed: true })),
      );
      await page.goto(url); // pairs this context with the server's token
      await page.locator("main").first().waitFor();
      for (const route of paths) {
        await page.goto(`${new URL(route, url).href}${hash}`);
        // Live streams keep the network busy, so "networkidle" never comes: wait for the content, then let it settle.
        await page.locator("main").first().waitFor();
        await page.waitForTimeout(800);
        const slug = route === "/" ? "home" : route.slice(1).replaceAll("/", "-");
        await page.screenshot({ path: join(out, `${engine}-${spec.name}-${slug}.png`), fullPage: true });
        const found = await page.evaluate(inspect, {
          target: TARGET,
          band: BAND,
          spacing: [...SPACING],
          touch: spec.touch,
        });
        if (route === paths[0] && found.shellTargets.length)
          lines.push(row("(shell)", spec.name, { ...EMPTY, smallTargets: found.shellTargets }));
        rows.push({ route, width: spec.name, ...found });
        lines.push(row(route, spec.name, found));
      }
      await context.close();
    }
  } finally {
    await browser.close();
  }
  writeFileSync(join(out, "audit.md"), `${lines.join("\n")}\n`);
  console.log(JSON.stringify({ engine, screens: rows.length, rows }));
}

if (import.meta.url === `file://${process.argv[1]}`) await main();
