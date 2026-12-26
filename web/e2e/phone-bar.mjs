// A phone's bottom bar with larger text: page zoom makes the screen narrower, a larger text size makes the buttons
// larger. The countdown to the meeting and More are in the window and can be pressed at every size, no button covers
// another, and what the bar has no room for is in the drawer by its name. A wide font changes none of it, and on a
// machine that draws slowly the countdown is never gone for a moment either.
// Usage: node e2e/phone-bar.mjs URL SCREENSHOT_DIR chromium|webkit
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { openAppWithSetupClosed } from "./chat-ready.mjs";
import { addFooterProofItems } from "./footer.mjs";
import { closeNavigation, openNavigation } from "./open-navigation.mjs";

const [url, shots, engine = "chromium"] = process.argv.slice(2);
mkdirSync(shots, { recursive: true });
const WIDTHS = [320, 390, 430];
const SIZES = [
  ...[1, 1.25, 1.5, 1.75, 2].map((zoom) => ({ name: `${zoom * 100}%`, zoom, text: null })),
  ...[20, 24].map((text) => ({ name: `${text}px`, zoom: 1, text })),
  // A runner or a phone without the app's font falls back to a wider one.
  { name: "200% wide", zoom: 2, text: null, wide: true },
  { name: "24px wide", zoom: 1, text: 24, wide: true },
];
const WIDE = "*, *::before { font-family: Verdana, 'DejaVu Sans', sans-serif !important; letter-spacing: 0.06em; }";
/** The footer decides in a later frame what fits; its last decision is for the room it has now. */
const decided = (page) =>
  page.waitForFunction(() => {
    const bar = document.querySelector("footer");
    if (!bar) return false;
    const style = getComputedStyle(bar);
    const room =
      bar.getBoundingClientRect().width - Number.parseFloat(style.paddingLeft) - Number.parseFloat(style.paddingRight);
    return Math.abs(Number(bar.dataset.footerWidth) - room) <= 1;
  });
const sound = {
  name: "rain",
  title: "Rain",
  kind: "stream",
  stream: {
    provider: "youtube",
    video: "tRsQsTMvPNg",
    frame_origin: "https://www.youtube-nocookie.com",
    embed_url: "https://www.youtube-nocookie.com/embed/tRsQsTMvPNg",
    watch_url: "https://www.youtube.com/watch?v=tRsQsTMvPNg",
  },
  module: null,
  plugin: null,
  selected: true,
  effective: true,
  fade_seconds: 0,
};

const browser = await (engine === "webkit" ? webkit : chromium).launch();
let cases = 0;
let slow = false;
let steady = 0;
/** A meeting that runs, so that the bar has a countdown. */
async function agenda(page) {
  const at = (minutes) => new Date(Date.now() + minutes * 60_000).toISOString();
  const current = { id: "a", title: "Planning", start: at(-10), end: at(50), all_day: false };
  await page.route("**/api/org/agenda", (route) =>
    route.fulfill({ json: { current, next: null, problem: null, timezone: "UTC", unanswered: 2 } }),
  );
}
try {
  for (const chosen of [false, true]) {
    const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
      hasTouch: true,
      isMobile: true,
      serviceWorkers: "block",
      // Nothing outside is asked, whatever the page would like to load.
      proxy: { server: "http://127.0.0.1:9", bypass: "127.0.0.1,localhost" },
    });
    const page = await context.newPage();
    await agenda(page);
    await page.route("**/api/system/sound/list", (route) =>
      route.fulfill({
        json: {
          selected: chosen ? sound.name : "off",
          effective: chosen ? sound.name : "off",
          soundscapes: chosen ? [sound] : [],
          signals: {},
          volume: 50,
          follow_theme: false,
          mute_in_meetings: false,
          duck_while_typing: false,
        },
      }),
    );
    await openAppWithSetupClosed(page, new URL(url));
    await page.getByRole("button", { name: /^Calendar: .*In Planning/ }).waitFor();
    for (const width of WIDTHS)
      for (const { name, zoom, text, wide } of SIZES) {
        const where = `${width} px at ${name}${chosen ? " with a sound" : ""}`;
        await page.setViewportSize({ width: Math.floor(width / zoom), height: Math.floor(844 / zoom) });
        await page.evaluate(
          ([text, font]) => {
            document.documentElement.style.fontSize = text ? `${text}px` : "";
            const sheet =
              document.getElementById("wide-font") ?? document.head.appendChild(document.createElement("style"));
            sheet.id = "wide-font";
            sheet.textContent = font;
          },
          [text, wide ? WIDE : ""],
        );
        await decided(page);
        // The bar and the footer measure themselves a frame or two later; both stand still when two looks agree.
        const look = () =>
          page.evaluate(() => {
            const seen = (element) => {
              const box = element.getBoundingClientRect();
              const hit = document.elementFromPoint((box.left + box.right) / 2, (box.top + box.bottom) / 2);
              return {
                name: element.getAttribute("aria-label") || element.textContent.trim(),
                left: Math.round(box.left * 10) / 10,
                right: Math.round(box.right * 10) / 10,
                free: element.contains(hit),
              };
            };
            const shown = (element) => !element.closest("[inert]") && element.getBoundingClientRect().width > 0;
            const all = (selector) => [...document.querySelectorAll(selector)].filter(shown).map(seen);
            return {
              width: innerWidth,
              bar: [...all("[data-phone-navigation] :is(a, button)"), ...all("footer button")],
              top: all(".workspace-topbar button"),
            };
          });
        let facts = await look();
        for (let same = 0, tries = 0; same < 3 && tries < 40; tries++) {
          await page.waitForTimeout(50);
          await decided(page);
          const next = await look();
          same = JSON.stringify(next) === JSON.stringify(facts) ? same + 1 : 0;
          facts = next;
        }
        const told = `${where}: ${JSON.stringify(facts)}`;
        for (const must of [/^Calendar: /, /^More status items/, /^Open navigation/])
          assert.ok(
            facts.bar.some((item) => must.test(item.name)),
            `${must} is in the bar, ${told}`,
          );
        for (const row of [facts.bar, facts.top])
          for (const [index, item] of row.entries()) {
            assert.ok(item.left >= -0.5 && item.right <= facts.width + 0.5, `${item.name} is in the window, ${told}`);
            assert.ok(item.free || row === facts.top, `${item.name} can be pressed, ${told}`);
            if (index) assert.ok(item.left >= row[index - 1].right - 0.5, `${item.name} covers another, ${told}`);
          }
        const wanted = [/^Today$/, /^Notifications/, /^Search$/, ...(chosen ? [/^(Play|Pause) Rain$/] : [])];
        const missing = wanted.filter((name) => !facts.bar.some((item) => name.test(item.name)));
        if (missing.length > 0) {
          await openNavigation(page);
          const drawer = page.locator("dialog.mobile-navigation");
          for (const name of wanted)
            assert.equal(
              await drawer.getByRole("link", { name }).or(drawer.getByRole("button", { name })).count(),
              missing.includes(name) ? 1 : 0,
              `${name} is in the bar or in the drawer, never in both, ${told}`,
            );
          // The account's row at the foot: its controls inside the drawer, none over another, no words over a control.
          const row = await drawer.getByRole("button", { name: "Close", exact: true }).evaluate((close) => {
            const box = (element) => element.getBoundingClientRect();
            const foot = box(close.closest("dialog"));
            const buttons = [...close.parentElement.querySelectorAll("button")];
            const over = (one, other) =>
              one.left < other.right - 0.5 &&
              other.left < one.right - 0.5 &&
              one.top < other.bottom - 0.5 &&
              other.top < one.bottom - 0.5;
            return {
              outside: buttons.filter((b) => box(b).right > foot.right + 0.5 || box(b).bottom > foot.bottom + 0.5)
                .length,
              covered: buttons.flatMap((b, i) => buttons.slice(i + 1).filter((other) => over(box(b), box(other))))
                .length,
              spilled: buttons.filter((b) => [...b.children].some((part) => box(part).right > box(b).right + 0.5))
                .length,
            };
          });
          assert.deepEqual(row, { outside: 0, covered: 0, spilled: 0 }, `the account's row, ${told}`);
          if (width === 390 && (name === "200%" || name === "24px"))
            await page.screenshot({
              path: join(shots, `phone-bar-${engine}-${chosen}-${name.replace(/[% ]+/g, "-")}-drawer.png`),
            });
          await closeNavigation(page);
        }
        if (width !== 430)
          await page.screenshot({
            path: join(shots, `phone-bar-${engine}-${chosen}-${width}-${name.replace(/[% ]+/g, "-")}.png`),
          });
        cases += 1;
      }
    await context.close();
  }

  // A slow machine: the layout is narrower at once, the window's resize event and the frames come late. The footer then
  // measures itself beside a navigation that has not given way yet, as a busy Linux runner showed. The countdown is there
  // at every moment, not only once everything has settled.
  const context = await browser.newContext({
    viewport: { width: 320, height: 844 },
    serviceWorkers: "block",
    proxy: { server: "http://127.0.0.1:9", bypass: "127.0.0.1,localhost" },
  });
  await context.addInitScript(() => {
    const frame = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (then) => window.setTimeout(() => frame(then), 200);
    const listen = window.addEventListener.bind(window);
    window.addEventListener = (type, listener, options) =>
      listen(type, type === "resize" ? (event) => window.setTimeout(() => listener(event), 300) : listener, options);
  });
  const page = await context.newPage();
  await agenda(page);
  await openAppWithSetupClosed(page, new URL(url));
  await page.getByRole("button", { name: /^Calendar: .*In Planning/ }).waitFor();
  for (const width of [256, 213, 183, 160, 320, 160]) {
    await page.setViewportSize({ width, height: 700 });
    for (let moment = 0; moment < 25; moment++) {
      const there = await page.evaluate(() =>
        [...document.querySelectorAll("footer button")].some(
          (button) => /^Calendar: /.test(button.getAttribute("aria-label") ?? "") && !button.closest("[inert]"),
        ),
      );
      assert.ok(there, `on a slow machine the countdown is gone for a moment at ${width} px`);
      await page.waitForTimeout(40);
    }
  }
  await context.close();
  slow = true;

  // More stands still while it is open: an item that is measured smaller there would come back into the bar, be too wide
  // again and leave, without end. Many widths, because it takes the right remainder of room.
  const still = await browser.newContext({
    viewport: { width: 390, height: 844 },
    serviceWorkers: "block",
    proxy: { server: "http://127.0.0.1:9", bypass: "127.0.0.1,localhost" },
  });
  const quiet = await still.newPage();
  await agenda(quiet);
  await addFooterProofItems(quiet);
  await openAppWithSetupClosed(quiet, new URL(url));
  // The version is an answer of its own and stands nowhere before it: arriving late, it is one item more, no unrest.
  await quiet.locator('[data-footer-content="@version"] button').waitFor({ state: "attached" });
  const more = quiet.getByRole("button", { name: "More status items" });
  for (const width of [240, 252, 264, 276, 288, 300, 312, 320, 334, 346, 360, 375, 390, 402, 412, 430, 440, 460, 479]) {
    await quiet.setViewportSize({ width, height: 844 });
    await decided(quiet);
    await more.click();
    await quiet.getByRole("region", { name: "More status items" }).waitFor();
    await quiet.waitForTimeout(150);
    const seen = new Set();
    for (let moment = 0; moment < 12; moment++) {
      seen.add(
        await quiet.evaluate(() =>
          [...document.querySelectorAll('footer [data-footer-hidden="overflow"]')]
            .map((part) => part.dataset.footerPart)
            .join(" "),
        ),
      );
      await quiet.waitForTimeout(30);
    }
    assert.equal(seen.size, 1, `More changes by itself at ${width} px: ${JSON.stringify([...seen])}`);
    await quiet.keyboard.press("Escape");
    steady += 1;
  }
  await still.close();
} finally {
  await browser.close();
}
console.log(JSON.stringify({ engine, cases, slow, steady }));
