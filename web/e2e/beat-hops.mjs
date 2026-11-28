// Real Chromium and WebKit layout, frames and transforms: the sidebar Heinzels hop on the album track's measured beat,
// phased by the host's playback position, still when paused, following a seek and a track change, and not at all
// under reduced motion. Usage: node e2e/beat-hops.mjs SCREENSHOT_DIR
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const [shots] = process.argv.slice(2);
mkdirSync(shots, { recursive: true });
const beats = JSON.parse(readFileSync(new URL("../src/sound/album-beats.json", import.meta.url), "utf8"));
const grid = beats.tracks["berlin-lunch"];
assert(grid, "berlin-lunch has a measured grid");
assert.equal(beats.tracks["paris-night"], undefined, "paris-night has no steady beat");
const EVERY = [1, 0.5, 2];
const hop = (seconds, every) => {
  const beat = ((seconds - grid.offsetSeconds) * grid.bpm) / 60;
  return beat < 0 ? 0 : Math.max(0, Math.sin(((beat / every) % 1) * Math.PI));
};

const server = await journeyServer("beat-hops");
await server.listen();
const address = server.httpServer.address();
assert(address && typeof address !== "string");

/** About `ms` of frames: each figure's lift in px and the host's position at that frame's time. */
const sample = (page, ms) =>
  page.evaluate(
    (duration) =>
      new Promise((resolve) => {
        const figures = [...document.querySelectorAll("[data-swarm-figure]")];
        const rows = [];
        const start = performance.now();
        const frame = (now) => {
          rows.push({
            position: window.beatFixture.positionAt(now),
            lifts: figures.map((figure) => -new DOMMatrixReadOnly(getComputedStyle(figure).transform).m42),
          });
          if (now - start < duration) requestAnimationFrame(frame);
          else resolve(rows);
        };
        requestAnimationFrame(frame);
      }),
    ms,
  );

/** How far each figure's hop is from the grid at the host's position, as a share of its tallest hop. */
function drift(rows) {
  return EVERY.map((every, index) => {
    const top = Math.max(...rows.map((row) => row.lifts[index]));
    assert(top > 2, `figure ${index} hops (${top} px)`);
    const errors = rows.map((row) => Math.abs(row.lifts[index] / top - hop(row.position, every))).sort((a, b) => a - b);
    return errors[Math.floor(errors.length / 2)];
  });
}

const result = { engines: [], synced: [], paused: [], seek: [], bob: [], reduced: [], errors: [] };
const browsers = [];
try {
  for (const [name, engine] of [
    ["chromium", chromium],
    ["webkit", webkit],
  ]) {
    const browser = await engine.launch().catch(() => engine.launch({ channel: "chrome" }));
    browsers.push(browser);
    for (const reducedMotion of ["no-preference", "reduce"]) {
      const page = await browser.newPage({ viewport: { width: 1280, height: 800 }, reducedMotion });
      page.on("pageerror", (error) => result.errors.push(`${name}: ${error}`));
      await page.goto(`http://127.0.0.1:${address.port}/e2e/beat-hops.html`);
      await page.locator("[data-swarm-figure]").nth(2).waitFor();
      if (reducedMotion === "reduce") {
        const rows = await sample(page, 800);
        result.reduced.push(rows.every((row) => row.lifts.every((lift) => lift === 0)));
        await page.close();
        continue;
      }
      result.engines.push(name);
      await page.waitForTimeout(300);
      result.synced.push(drift(await sample(page, 2500)).every((error) => error < 0.15));
      await page.screenshot({ path: join(shots, `beat-hops-${name}.png`) });
      await page.evaluate(() => window.beatFixture.pause());
      await page.waitForTimeout(200);
      const paused = await sample(page, 600);
      result.paused.push(paused.every((row) => row.lifts.every((lift) => lift === 0)));
      await page.evaluate(() => {
        window.beatFixture.play();
        window.beatFixture.seek(123.4);
      });
      await page.waitForTimeout(300);
      result.seek.push(drift(await sample(page, 2000)).every((error) => error < 0.15));
      await page.evaluate(() => window.beatFixture.track("paris-night"));
      await page.waitForTimeout(300);
      const bob = await sample(page, 1500);
      const lifts = bob.flatMap((row) => row.lifts);
      // Two px on the 80 px strip, at most 2.4 times that on the tallest stage.
      result.bob.push(Math.max(...lifts) > 0 && Math.max(...lifts) <= 4.8 && Math.min(...lifts) >= 0);
      await page.close();
    }
  }
} finally {
  for (const browser of browsers) await browser.close();
  await server.close();
}
console.log(JSON.stringify(result));
