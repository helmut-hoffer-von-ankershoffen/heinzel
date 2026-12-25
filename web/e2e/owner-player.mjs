// Owner reports on the 0.9.58 album player, mounted in Chromium and WebKit, desktop and phone, on a private Vite
// server (never a live app): a track chosen in the menu moves playback (raws4), a truncated track name shows in full on
// hover and focus (q95ko), the floating player resizes by its border instead of a slider (030f4), and the speaker's
// Sound popover lies fully inside the window with the sidebar collapsed and after expanding it (xccg5, ylm0k).
// Usage: node e2e/owner-player.mjs [SCREENSHOT_DIR]   (prints one JSON object)
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { closeNavigation, openNavigation } from "./open-navigation.mjs";
import { journeyServer } from "./vite-server.mjs";

const [shots] = process.argv.slice(2);
if (shots) mkdirSync(shots, { recursive: true });
const LONG = "Paris Interlude: Afternoon to Evening Along the Seine";
const VIEWPORTS = {
  desktop: { viewport: { width: 1280, height: 800 } },
  phone: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true },
  // The iPhone app's workspace view, upright and sideways, as the hosted phone journey drives it.
  "ios-portrait": {
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
    userAgent:
      "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1",
  },
  landscape: {
    viewport: { width: 667, height: 375 },
    isMobile: true,
    hasTouch: true,
    userAgent:
      "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1",
  },
};

const server = await journeyServer("owner-player");
await server.listen();
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const results = [];

/** The element's box lies inside the window and its centre is not covered by anything else. */
async function inWindow(locator, where) {
  const facts = await locator.evaluate((element) => {
    const box = element.getBoundingClientRect();
    const hit = document.elementFromPoint(box.left + box.width / 2, box.top + Math.min(box.height / 2, 40));
    return {
      box: { left: box.left, top: box.top, right: box.right, bottom: box.bottom },
      width: document.documentElement.clientWidth,
      height: document.documentElement.clientHeight,
      visible: element.contains(hit),
    };
  });
  const { box, width, height } = facts;
  assert.ok(
    box.left >= 0 && box.top >= 0 && box.right <= width + 0.5 && box.bottom <= height + 0.5,
    `${where}: outside the window ${JSON.stringify(facts)}`,
  );
  assert.ok(facts.visible, `${where}: covered`);
}

try {
  for (const [engineName, engine] of [
    ["chromium", chromium],
    ["webkit", webkit],
  ]) {
    const browser = await engine.launch();
    try {
      for (const [form, options] of Object.entries(VIEWPORTS)) {
        const where = `${engineName} ${form}`;
        const context = await browser.newContext({ ...options, serviceWorkers: "block" });
        // As the hosted phone journey found it: floating at its first, bottom-anchored place, full default width.
        const ios = form === "landscape" || form === "ios-portrait";
        // A phone starts attached to the drawer; these journeys drive the floating card, as a viewer who detached it.
        if (ios || form === "phone")
          await context.addInitScript(() =>
            localStorage.setItem(
              "hz.sound.player",
              JSON.stringify({ docked: false, phone: false, phoneChosen: true, x: null, y: null, width: null }),
            ),
          );
        const page = await context.newPage();
        const errors = [];
        page.on("pageerror", (error) => errors.push(String(error)));
        // The video host's player: it answers the embed API and records every command and every load.
        await context.route("https://www.youtube-nocookie.com/embed/**", (route) =>
          route.fulfill({
            contentType: "text/html",
            body: `<!doctype html><body style="margin:0;background:#123"><script>
              window.commands = [];
              window.loads = Number(sessionStorage.getItem("loads") ?? 0) + 1;
              sessionStorage.setItem("loads", String(window.loads));
              addEventListener("message", (event) => {
                let message; try { message = JSON.parse(event.data); } catch { return; }
                if (message.event === "listening") parent.postMessage(JSON.stringify({ event: "onReady" }), event.origin);
                if (message.event !== "command") return;
                window.commands.push(message.func);
                if (message.func === "playVideo")
                  parent.postMessage(JSON.stringify({ event: "onStateChange", info: 1 }), event.origin);
              });
            </script></body>`,
          }),
        );
        await page.goto(`http://127.0.0.1:${address.port}/e2e/owner-player.html${ios ? "?ios=1" : ""}`);
        const player = page.getByRole("region", { name: "Dreaming of Electric Snow player" });
        const shot = async (name) => {
          if (shots) await page.screenshot({ path: join(shots, `${engineName}-${form}-${name}.png`) });
        };
        if (ios) {
          // The floating player is fully visible and never covers the top bar: "Open navigation" stays tappable
          // with the album player floating, upright and sideways.
          const album = page.getByRole("region", { name: "Dreaming of Electric Snow player" });
          await album.waitFor();
          const navigation = page.getByRole("button", { name: "Open navigation", exact: true });
          const clear = async (card, what) => {
            await inWindow(card, `${where} ${what}`);
            const facts = await page.evaluate(() => {
              const bar = document.querySelector(".workspace-topbar")?.getBoundingClientRect();
              const card = document.querySelector("section[data-dock='floating']")?.getBoundingClientRect();
              const button = [...document.querySelectorAll("button")].find(
                (element) => element.getAttribute("aria-label") === "Open navigation",
              );
              const box = button.getBoundingClientRect();
              const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
              return { barBottom: bar?.bottom ?? 0, cardTop: card?.top, tappable: button.contains(hit) };
            });
            assert.ok(facts.tappable, `${where} ${what}: Open navigation is covered ${JSON.stringify(facts)}`);
            assert.ok(facts.cardTop >= facts.barBottom, `${where} ${what}: below the top bar ${JSON.stringify(facts)}`);
          };
          await clear(album, "album player");
          await shot("ios-album-floating");
          if (form === "ios-portrait") {
            const reach = async (name) => {
              const button = album.getByRole("button", { name, exact: true });
              await button.waitFor();
              await inWindow(button, `${where} ${name}`);
              return button;
            };
            const title = album.locator("header p").first();
            const titled = async (what) => {
              const width = (await title.boundingBox()).width;
              assert.ok(width >= 88, `${where} ${what}: title has ${width}px`);
            };
            await titled("floating");
            // A card remembered at the narrowest width (the maintainer's report) keeps its title and one playback row.
            await page.getByRole("button", { name: "Resize the player (drag, or arrow keys)" }).press("Home");
            await titled("narrowest");
            const row = await album.getByRole("group", { name: "Album playback" }).evaluate((group) => ({
              card: group.closest("section").getBoundingClientRect().width,
              boxes: [...group.children].map((child) => {
                const box = child.getBoundingClientRect();
                return [
                  child.tagName,
                  Math.round(box.left),
                  Math.round(box.top + box.height / 2),
                  Math.round(box.width),
                ];
              }),
            }));
            const middles = row.boxes.map((box) => box[2]);
            assert.ok(
              Math.max(...middles) - Math.min(...middles) < 8,
              `${where}: one playback row ${JSON.stringify(row)}`,
            );
            await reach("Dock the player in the sidebar");
            await shot("ios-narrowest");
            await (await reach("Dock the player in the sidebar")).tap();
            const drawer = page.getByRole("dialog", { name: "Main", exact: true });
            await drawer.waitFor();
            await page.waitForFunction(() => document.querySelector('section[data-dock="docked"]'));
            await reach("Pause Album");
            await titled("docked");
            await shot("ios-docked");
            // The drawer's own popover stays above the docked card.
            await drawer.getByRole("button", { name: /^Choose a soundscape/ }).tap();
            const sound = page.getByRole("dialog", { name: "Sound", exact: true });
            await sound.getByRole("slider").first().waitFor();
            await inWindow(sound, `${where} popover over the docked player`);
            await shot("ios-docked-popover");
            await page.keyboard.press("Escape");
            await sound.waitFor({ state: "hidden" });
            // Escape and the backdrop close the drawer; the docked card goes with it and returns with it.
            if (await drawer.isVisible()) await page.keyboard.press("Escape");
            await drawer.waitFor({ state: "hidden" });
            await album.waitFor({ state: "hidden" });
            await navigation.tap();
            await album.waitFor();
            await page.touchscreen.tap(385, 420);
            await drawer.waitFor({ state: "hidden" });
            await navigation.tap();
            await (await reach("Pop the player out of the sidebar")).tap();
            await drawer.waitFor({ state: "hidden" });
            await clear(album, "popped out again");
          }
          await navigation.tap();
          const drawer = page.getByRole("dialog", { name: "Main", exact: true });
          await drawer.waitFor();
          if (form === "landscape") {
            // The YouTube player too: whole, at least the provider's 200 x 200, inside the screen, aspect kept.
            await drawer.getByRole("button", { name: /^Choose a soundscape/ }).tap();
            await page
              .getByRole("dialog", { name: "Sound", exact: true })
              .getByRole("radio", { name: /^Example FM/ })
              .tap();
            await drawer.waitFor({ state: "hidden" });
            const fm = page.getByRole("region", { name: "Example FM player" });
            const frame = fm.locator("iframe");
            await frame.waitFor();
            await page.waitForTimeout(300);
            await clear(fm, "YouTube player");
            await shot("landscape-video");
            const box = await frame.boundingBox();
            assert.ok(box.width >= 200 && box.height >= 200, `${where}: provider minimum ${JSON.stringify(box)}`);
            assert.ok(box.y >= 0 && box.y + box.height <= 375 + 0.5, `${where}: video inside ${JSON.stringify(box)}`);
            assert.ok(Math.abs(box.width / box.height - 16 / 9) < 0.03, `${where}: aspect kept ${JSON.stringify(box)}`);
            await navigation.tap();
            await drawer.waitFor();
          }
          await drawer.getByRole("button", { name: "Close", exact: true }).tap();
          await drawer.waitFor({ state: "hidden" });
          assert.deepEqual(errors, [], `${where}: page errors`);
          results.push({ engine: engineName, form, ok: true });
          await context.close();
          continue;
        }
        if (form === "phone") {
          // Upright the speaker is in the drawer, sideways in the rail: its popover must fit both windows (xccg5).
          await openNavigation(page);
          const speaker = page.getByRole("button", { name: /^Choose a soundscape/ });
          await inWindow(speaker, `${where} drawer speaker`);
          await speaker.click();
          const sound = page.getByRole("dialog", { name: "Sound", exact: true });
          await sound.getByRole("slider").first().waitFor();
          await inWindow(sound, `${where} drawer popover`);
          await shot("popover-drawer");
          await page.keyboard.press("Escape");
          await sound.waitFor({ state: "hidden" });
          await closeNavigation(page);
          await page.setViewportSize({ width: 667, height: 375 });
          await page.getByRole("button", { name: "Expand navigation" }).waitFor();
          await inWindow(speaker, `${where} rail speaker beside the floating album`);
          await speaker.click();
          await inWindow(sound, `${where} landscape rail popover`);
          await page.keyboard.press("Escape");
          await sound.waitFor({ state: "hidden" });
          await page.setViewportSize(options.viewport);
          await page.getByRole("button", { name: /^Open navigation/ }).waitFor();
        }
        await player.waitFor();
        // Measure the sidebar at its final width, not during its expand transition.
        await page.waitForFunction(() => !document.getAnimations().some((run) => run instanceof CSSTransition));
        if (form === "desktop") {
          // Desktop: both directions of the dock control are on screen.
          const dock = player.getByRole("button", { name: "Dock the player in the sidebar", exact: true });
          if (await dock.isVisible()) await dock.click();
          const popOut = player.getByRole("button", { name: "Pop the player out of the sidebar", exact: true });
          await inWindow(popOut, `${where} pop-out control`);
          await popOut.click();
          await inWindow(dock, `${where} dock control`);
          await shot("desktop-floating");
          await dock.click();
          await popOut.waitFor();
        }
        // 8n26m: the docked artwork has rounded corners, inset from the panel.
        const corner = await player
          .locator("[data-player-stage]")
          .evaluate((element) => Number.parseFloat(getComputedStyle(element).borderTopLeftRadius));
        assert.ok(corner >= 6, `${where}: rounded docked artwork (${corner}px)`);
        await shot("docked-artwork");

        // q0h28: Share, pop-out and close in one row at the top right on the album title's line; the byline keeps
        // the full width; the header is no taller than two title lines (or the controls) plus the byline.
        const head = player.locator("header");
        const layout = await head.evaluate((header) => {
          const box = (element) => element.getBoundingClientRect();
          const row = header.querySelector("[data-player-title-row]");
          const title = row.querySelector("p");
          const byline = header.querySelector("[data-player-byline-row]");
          const controls = [...row.querySelectorAll("[data-pane-chrome] button")].map(box);
          const share = header.querySelector('[aria-label="Share"]');
          const withShare = box(header).height;
          share.style.display = "none";
          const without = box(header).height;
          share.style.display = "";
          const style = getComputedStyle(header);
          return {
            names: [...row.querySelectorAll("[data-pane-chrome] button")].map((b) => b.getAttribute("aria-label")),
            tops: new Set(controls.map((rect) => Math.round(rect.top))).size,
            titleTop: box(title).top,
            controlTop: controls[0].top,
            controlHeight: controls[0].height,
            lineHeight: Number.parseFloat(getComputedStyle(title).lineHeight),
            row: box(row).height,
            bylineWidth: box(byline).width,
            headerInner:
              box(header).width - Number.parseFloat(style.paddingLeft) - Number.parseFloat(style.paddingRight),
            bylineHeight: box(byline).height,
            padding: Number.parseFloat(style.paddingTop) + Number.parseFloat(style.paddingBottom),
            gap: Number.parseFloat(style.rowGap) || 0,
            withShare,
            without,
          };
        });
        const facts = JSON.stringify(layout);
        assert.deepEqual(layout.names.slice(0, 1), ["Share"], `${where}: Share leads the controls ${facts}`);
        assert.ok(layout.names.includes("Hide the player (sound keeps playing)"), `${where}: hide in the row ${facts}`);
        assert.equal(layout.tops, 1, `${where}: the controls share one row ${facts}`);
        assert.ok(layout.controlTop <= layout.titleTop + 2, `${where}: on the album title's line ${facts}`);
        assert.ok(Math.abs(layout.bylineWidth - layout.headerInner) <= 1, `${where}: byline full width ${facts}`);
        assert.ok(
          layout.row <= Math.max(2 * layout.lineHeight + 6, layout.controlHeight) + 1,
          `${where}: title row no taller than two lines or the controls ${facts}`,
        );
        assert.ok(
          layout.withShare <= layout.padding + layout.row + layout.gap + layout.bylineHeight + 1,
          `${where}: header height ${facts}`,
        );
        assert.equal(layout.withShare, layout.without, `${where}: Share adds no height ${facts}`);
        await shot("header-layout");
        await player.getByRole("button", { name: "Share", exact: true }).click();
        assert.deepEqual(await page.evaluate(() => window.shared.at(-1)), {
          title: "Berlin Morning",
          url: "https://soundcloud.com/latentheinzels/berlin-morning-riemanns",
        });
        await shot("header-share");

        // x1oma: the host's current track title shows from the restored start, after Next, and after a change made
        // outside the page (the widget or the system player), paused too.
        const trackTitle = (text) => player.locator("p", { hasText: text }).first();
        await trackTitle("Berlin Morning").waitFor();
        await player.getByRole("button", { name: "Next track", exact: true }).click();
        await trackTitle("Paris Interlude: Afternoon").waitFor();
        await page.evaluate(() => {
          Object.assign(window.albumState, { title: "Paris Interlude: Evening to Night", playing: false });
          window.albumState.media = { ...window.albumState.media, selectedTrackID: "paris-evening-to-night" };
          window.dispatchEvent(new Event("heinzel-album-change"));
        });
        await trackTitle("Paris Interlude: Evening to Night").waitFor();
        await player.getByRole("button", { name: "Play Album", exact: true }).waitFor();
        await shot("title-after-widget-change");
        await page.evaluate(() => {
          window.albumState.playing = true;
          window.dispatchEvent(new Event("heinzel-album-change"));
        });
        await player.getByRole("button", { name: "Pause Album", exact: true }).waitFor();

        // raws4: the menu's choice reaches the host as `select` for that track, and the card follows it.
        await player.getByRole("combobox", { name: "Choose album track" }).selectOption({ label: LONG });
        await player.locator("p", { hasText: LONG }).waitFor();
        const calls = await page.evaluate(() => window.albumCalls);
        assert.ok(
          calls.some(([action, options]) => action === "select" && options?.trackID === "paris-afternoon-to-evening"),
          `${where}: select reached the host`,
        );
        assert.equal(await page.evaluate(() => window.albumState.positionSeconds), 0, `${where}: playback moved`);
        assert.equal(await page.evaluate(() => window.albumState.playing), true, `${where}: the chosen track plays`);

        if (form === "phone") {
          // The rest where a phone keeps the player: docked in the drawer, which opens with it. Floating, the page's
          // whole width would hold the long name.
          await player.getByRole("button", { name: "Dock the player in the sidebar", exact: true }).click();
          await page.waitForFunction(() => document.querySelector('section[data-dock="docked"]'));
          await page.locator("dialog.mobile-navigation").waitFor();
        }
        // q95ko: the truncated name carries the full name as its tooltip and shows it in full on keyboard focus.
        const name = player.locator("p", { hasText: LONG });
        assert.equal(await name.getAttribute("title"), LONG);
        const clipped = await name.evaluate((element) => element.scrollWidth > element.clientWidth);
        assert.ok(clipped, `${where}: the fixture name is truncated`);
        await name.focus();
        await page.waitForTimeout(50);
        assert.equal(
          await name.evaluate(
            (element) => element.scrollWidth <= element.clientWidth && element === document.activeElement,
          ),
          true,
          `${where}: focus reveals the whole name`,
        );
        await shot("track-focus");
        await name.blur();

        // myc3g: Full screen shows the same artwork element over the whole window; leaving it changes no playback.
        const before = await page.evaluate(() => [window.albumCalls.length, window.albumState.positionSeconds]);
        await player.getByRole("button", { name: "Full screen", exact: true }).click();
        const stage = player.locator("[data-player-stage]");
        await page.waitForFunction(() => {
          // WebKit sizes the element before it reports the change: wait for both.
          const stage = document.querySelector("[data-player-stage]");
          const element = stage?.getBoundingClientRect();
          return (
            stage?.hasAttribute("data-fullscreen") &&
            element.width >= window.innerWidth - 1 &&
            element.height >= window.innerHeight - 1
          );
        });
        assert.equal(await stage.getAttribute("data-fullscreen"), "true", `${where}: full screen`);
        assert.ok(
          await stage
            .locator("img")
            .evaluate((image) => image.clientHeight <= innerHeight && image.clientWidth <= innerWidth),
          `${where}: the track art is contained, never cropped`,
        );
        await shot("full-screen");
        // A headless browser keeps Escape for its own full screen UI, so leave with the same button here; the
        // window-filling fallback's Escape is covered by AlbumControls.test.tsx.
        await player.getByRole("button", { name: "Exit full screen", exact: true }).click();
        await page.waitForFunction(
          () => !document.querySelector("[data-player-stage]")?.hasAttribute("data-fullscreen"),
        );
        const after = await page.evaluate(() => [
          window.albumCalls.slice(0).filter(([action]) => action !== "status").length,
          window.albumState.positionSeconds,
        ]);
        const transport = await page.evaluate(
          (from) => window.albumCalls.slice(from).filter(([action]) => action !== "status"),
          before[0],
        );
        assert.deepEqual(transport, [], `${where}: no transport command around full screen`);
        assert.equal(after[1], before[1], `${where}: same position`);

        if (form === "desktop") {
          // xccg5: the collapsed rail's speaker opens a complete popover inside the window.
          const speaker = page.getByRole("button", { name: /^Choose a soundscape/ });
          const sound = page.getByRole("dialog", { name: "Sound", exact: true });
          await page.getByRole("button", { name: "Collapse navigation" }).click();
          await speaker.click();
          await sound.getByRole("slider").first().waitFor();
          await inWindow(sound, `${where} collapsed popover`);
          await shot("popover-collapsed");
          await page.keyboard.press("Escape");
          await sound.waitFor({ state: "hidden" });
          // ylm0k: after expanding, the popover is placed afresh and is not hidden under the docked player.
          await page.getByRole("button", { name: "Expand navigation" }).click();
          await speaker.click();
          await sound.getByRole("slider").first().waitFor();
          await inWindow(sound, `${where} expanded popover`);
          await inWindow(sound.getByRole("slider").first(), `${where} expanded volume`);
          await shot("popover-expanded");
          await page.keyboard.press("Escape");

          // 030f4: no width slider; the corner drags like a window's and the width is remembered.
          await player.getByRole("button", { name: "Pop the player out of the sidebar" }).click();
          assert.equal(await player.getByRole("slider", { name: /width/i }).count(), 0, `${where}: no width slider`);
          const corner = player.getByRole("button", { name: "Resize the player (drag, or arrow keys)" });
          const before = await player.boundingBox();
          await shot("floating-before");
          const grip = await corner.boundingBox();
          await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
          await page.mouse.down();
          await page.mouse.move(grip.x + grip.width / 2 + 120, grip.y + grip.height / 2, { steps: 6 });
          await page.mouse.up();
          const after = await player.boundingBox();
          await shot("floating-dragged");
          assert.ok(
            Math.abs(after.width - (before.width + 120)) <= 2,
            `${where}: dragged ${before.width} -> ${after.width}`,
          );
          // The artwork keeps its aspect: it grows in both directions with the card.
          const art = await player
            .locator("img")
            .first()
            .evaluate((image) => [image.clientWidth, image.clientHeight]);
          assert.ok(Math.abs(art[0] / art[1] - 16 / 9) < 0.02 && art[0] > before.width, `${where}: artwork ${art}`);
          const stored = await page.evaluate(() => JSON.parse(localStorage.getItem("hz.sound.player")).width);
          assert.ok(Math.abs(stored - after.width) <= 2, `${where}: width persisted`);
          await corner.focus();
          await page.keyboard.press("Home");
          assert.equal(Math.round((await player.boundingBox()).width), 202, `${where}: Home is the minimum`);
          await page.keyboard.press("Shift+ArrowRight");
          assert.equal(Math.round((await player.boundingBox()).width), 266, `${where}: keyboard steps`);
          await inWindow(player, `${where} floating player`);
          await shot("floating-resized");

          // myc3g on a YouTube soundscape: the video's container goes full screen with the same frame inside it.
          await page.getByRole("button", { name: /^Choose a soundscape/ }).click();
          await page
            .getByRole("dialog", { name: "Sound", exact: true })
            .getByRole("radio", { name: /^Example FM/ })
            .click();
          const fm = page.getByRole("region", { name: "Example FM player" });
          const frame = fm.locator("iframe");
          await frame.waitFor();
          const video = await (await frame.elementHandle()).contentFrame();
          await video.waitForFunction(() => window.commands?.includes("playVideo"));
          await frame.evaluate((element) => {
            window.fmFrame = element;
          });
          await fm.getByRole("button", { name: "Full screen", exact: true }).click();
          await page.waitForFunction(() => {
            const box = window.fmFrame.getBoundingClientRect();
            return box.width >= window.innerWidth - 1 && box.height >= window.innerHeight - 1;
          });
          await shot("youtube-full-screen");
          await fm.getByRole("button", { name: "Exit full screen", exact: true }).click();
          await page.waitForFunction(() => !window.fmFrame.closest("[data-fullscreen]"));
          assert.equal(await frame.evaluate((element) => element === window.fmFrame), true, `${where}: same frame`);
          const commands = await video.evaluate(() => window.commands);
          assert.deepEqual(
            commands.filter((name) => /seekTo|pauseVideo|stopVideo|loadVideo/.test(name)),
            [],
            `${where}: the stream was neither sought nor paused`,
          );
          assert.equal(await video.evaluate(() => window.loads), 1, `${where}: the frame never reloaded`);

          // x1oma: picking the album from the speaker starts it with its track title showing at once.
          await page.getByRole("button", { name: /^Choose a soundscape/ }).click();
          await page
            .getByRole("dialog", { name: "Sound", exact: true })
            .getByRole("radio", { name: /^Dreaming of Electric Snow/ })
            .click();
          await player.waitFor();
          await player
            .locator("p", { hasText: await page.evaluate(() => window.albumState.title) })
            .first()
            .waitFor();
          await shot("title-after-album-pick");

          // Full screen for static artwork too: the album cover, contained on a dark backdrop; playback goes on.
          const cover = player.locator("[data-player-stage] img");
          await cover.waitFor();
          const coverCalls = await page.evaluate(() => window.albumCalls.length);
          await player.getByRole("button", { name: "Full screen", exact: true }).focus();
          await page.keyboard.press("Enter");
          await page.waitForFunction(() => {
            const stage = document.querySelector("[data-player-stage]");
            const box = stage?.getBoundingClientRect();
            return (
              stage?.hasAttribute("data-fullscreen") && box.width >= innerWidth - 1 && box.height >= innerHeight - 1
            );
          });
          const look = await cover.evaluate((image) => ({
            fit: getComputedStyle(image).objectFit,
            backdrop: getComputedStyle(image.closest("[data-player-stage]")).backgroundColor,
            inside: image.clientWidth <= innerWidth && image.clientHeight <= innerHeight,
          }));
          assert.ok(look.inside, `${where}: the whole artwork fits the window ${JSON.stringify(look)}`);
          assert.equal(look.fit, "contain", `${where}: contained`);
          assert.equal(look.backdrop, "rgb(0, 0, 0)", `${where}: dark backdrop`);
          await shot("cover-full-screen");
          await player.getByRole("button", { name: "Exit full screen", exact: true }).click();
          await page.waitForFunction(
            () => !document.querySelector("[data-player-stage]")?.hasAttribute("data-fullscreen"),
          );
          const transport = await page.evaluate(
            (from) => window.albumCalls.slice(from).filter(([action]) => action !== "status"),
            coverCalls,
          );
          assert.deepEqual(transport, [], `${where}: no transport command around cover full screen`);
        }

        // Two albums: both stand in the speaker's list, a pick plays that one, and square and upright art show whole in
        // a card that keeps its height.
        const albumCard = page.getByRole("region", { name: /^(Dreaming of Electric Snow|Stay Close .*) player$/ });
        const pickAlbum = async (title) => {
          const speaker = page.getByRole("button", { name: /^Choose a soundscape/ });
          if (!(await speaker.isVisible())) await openNavigation(page);
          await speaker.click();
          const sound = page.getByRole("dialog", { name: "Sound", exact: true });
          await sound.getByRole("slider").first().waitFor();
          await inWindow(sound, `${where} popover with both albums`);
          const rows = sound.getByRole("radio").filter({ has: page.locator("img") });
          assert.deepEqual(
            await rows.evaluateAll((all) => all.map((row) => row.querySelector("span > span").textContent)),
            ["Stay Close Until We See the Light", "Dreaming of Electric Snow"],
            `${where}: both albums, newest first`,
          );
          await shot(`albums-before-${title.split(" ")[0].toLowerCase()}`);
          await rows.filter({ hasText: title }).click();
          await sound.waitFor({ state: "hidden" });
          if (!(await albumCard.isVisible())) await openNavigation(page);
          await page.getByRole("region", { name: `${title} player`, exact: true }).waitFor();
        };
        const look = async (what) => {
          const facts = await albumCard.evaluate(async (card) => {
            const image = card.querySelector("[data-player-stage] img");
            await image.decode();
            return {
              height: Math.round(card.getBoundingClientRect().height),
              fit: getComputedStyle(image).objectFit,
              upright: image.naturalHeight > image.naturalWidth,
            };
          });
          assert.equal(facts.fit, "contain", `${where} ${what}: whole art`);
          await shot(`albums-${what}`);
          return facts;
        };
        await pickAlbum("Stay Close Until We See the Light");
        const cover = await look("second-cover");
        await albumCard.getByRole("button", { name: "Next track", exact: true }).click();
        await albumCard.locator("p", { hasText: "Can I Pay for Your Drink?" }).waitFor();
        const second = await look("second-track");
        assert.ok(cover.upright && second.upright, `${where}: the second album's art is upright`);
        const page2 = "https://latent-heinzels.com/stay-close-until-we-see-the-light/movie/2/";
        assert.equal(await albumCard.getByRole("link", { name: "Latent Heinzels" }).getAttribute("href"), page2);
        await albumCard.getByRole("button", { name: "Share", exact: true }).click();
        assert.deepEqual(await page.evaluate(() => window.shared.at(-1)), {
          title: "Can I Pay for Your Drink?",
          url: page2,
        });
        await pickAlbum("Dreaming of Electric Snow");
        const first = await look("first-cover");
        assert.equal(first.upright, false, `${where}: the first album's art is square`);
        assert.deepEqual([cover.height, second.height], [first.height, first.height], `${where}: one card height`);
        assert.deepEqual(errors, [], `${where}: page errors`);
        results.push({ engine: engineName, form, ok: true });
        await context.close();
      }
    } finally {
      await browser.close();
    }
  }
} finally {
  await server.close();
}
console.log(JSON.stringify({ results }));
