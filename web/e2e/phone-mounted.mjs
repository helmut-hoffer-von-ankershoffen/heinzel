// Mounted Shell regression; use the isolated web_ui_test.py fixture server, never the live app.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { webkit } from "playwright-core";

const [url, shots] = process.argv.slice(2);
assert.ok(url && shots, "Usage: node e2e/phone-mounted.mjs FIXTURE_URL SCREENSHOT_DIR");
assert.equal(new URL(url).hostname, "127.0.0.1");
mkdirSync(shots, { recursive: true });
const title = "Dreaming of Electric Snow";
const browser = await webkit.launch();
const evidence = [];
try {
  for (const viewport of [
    { width: 390, height: 844 },
    { width: 667, height: 375 },
  ]) {
    const context = await browser.newContext({
      viewport,
      isMobile: true,
      hasTouch: true,
      serviceWorkers: "block",
      userAgent:
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1",
      proxy: { server: "http://127.0.0.1:9", bypass: "127.0.0.1,localhost" },
    });
    const external = [];
    await context.route("**/*", (route) => {
      const address = new URL(route.request().url());
      if (address.origin === new URL(url).origin) return route.continue();
      external.push(address.origin);
      return route.abort();
    });
    await context.route("https://www.youtube-nocookie.com/embed/**", (route) =>
      route.fulfill({
        contentType: "text/html",
        body: `<!doctype html><script>
        window.commands = [];
        addEventListener('message', event => {
          let m; try { m = JSON.parse(event.data); } catch { return; }
          if (m.event === 'listening') parent.postMessage(JSON.stringify({event:'onReady'}), event.origin);
          if (m.event !== 'command') return;
          commands.push(m.func);
          if (m.func === 'playVideo' || m.func === 'pauseVideo')
            parent.postMessage(JSON.stringify({event:'onStateChange',info:m.func === 'playVideo' ? 1 : 2}),event.origin);
        });
      </script>`,
      }),
    );
    // A phone starts attached to the drawer; this journey drives the floating card, as a viewer who detached it.
    await context.addInitScript(() =>
      localStorage.setItem("hz.sound.player", JSON.stringify({ phone: false, phoneChosen: true })),
    );
    await context.addInitScript(() => {
      // Same catalog/snapshot as AlbumControls.test.tsx; only the trusted host boundary is synthetic.
      window.albumCalls = [];
      window.albumFixture = {
        phase: "ready",
        verified: 37,
        total: 37,
        verifiedBytes: 800,
        totalBytes: 800,
        error: null,
        title: "Berlin Morning",
        active: false,
        playing: false,
        muted: false,
        effectiveGain: 1,
        repeatMode: "Album",
        positionSeconds: 18,
        durationSeconds: 180,
        media: {
          albumID: "electric",
          selectedTrackID: "berlin-morning",
          tracks: [
            { id: "berlin-morning", title: "Berlin Morning" },
            { id: "berlin-evening", title: "Berlin Evening" },
          ],
          extendedVideo: null,
        },
      };
      window.heinzelDesktop = {
        clientFlavor: "native",
        clientOS: "iOS",
        mobileWorkspace: true,
        albumRelease: true,
        album: async (action) => {
          window.albumCalls.push(action);
          if (action === "play") Object.assign(window.albumFixture, { active: true, playing: true });
          if (action === "toggle") window.albumFixture.playing = !window.albumFixture.playing;
          if (action === "releasePlayback") Object.assign(window.albumFixture, { active: false, playing: false });
          window.albumFixture.advancing = window.albumFixture.playing;
          return structuredClone(window.albumFixture);
        },
      };
    });
    const page = await context.newPage();
    const geometry = async (locator, control = false) => {
      await locator.waitFor({ state: "visible" });
      if (control) await locator.scrollIntoViewIfNeeded();
      const box = await locator.boundingBox();
      assert.ok(
        box &&
          box.x >= -1 &&
          box.y >= -1 &&
          box.x + box.width <= viewport.width + 1 &&
          box.y + box.height <= viewport.height + 1,
        `offscreen: ${JSON.stringify(box)}`,
      );
      if (control) {
        assert.ok(box.width >= 24 && box.height >= 24, "minimum target size");
        assert.ok(
          await locator.evaluate((el) => {
            const r = el.getBoundingClientRect();
            return el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
          }),
          "control is covered",
        );
      }
    };
    const speaker = page.getByRole("button", { name: /^Choose a soundscape/ });
    const picker = page.getByRole("dialog", { name: "Sound", exact: true });
    const openPicker = async () => {
      if (!(await speaker.isVisible())) await page.getByRole("button", { name: "Open navigation", exact: true }).tap();
      await geometry(speaker, true);
      await speaker.tap();
      await geometry(picker);
    };
    // The visualiser's stage opens below a phone's bar once sound plays and lifts the bar by its own height: on a busy
    // Mac only after the card stands there. So it is held shut until then.
    const stage = page.locator(".workspace-area > [data-viz-stage]");
    const holdStage = () => stage.evaluate((node) => node.style.setProperty("height", "0", "important"));
    const openStage = async () => {
      await stage.evaluate((node) => node.style.removeProperty("height"));
      await page.waitForFunction(
        () => document.querySelector(".workspace-area > [data-viz-stage]").getBoundingClientRect().height >= 80,
      );
    };
    const closeDrawer = async () => {
      const drawer = page.getByRole("dialog", { name: "Main", exact: true });
      if (await drawer.isVisible()) await drawer.getByRole("button", { name: "Close", exact: true }).tap();
    };
    try {
      await page.goto(url);
      await page.locator("#splash").waitFor({ state: "hidden" });
      await openPicker();
      assert.equal(await page.evaluate(() => window.albumCalls.includes("play")), false);
      await holdStage();
      await picker.getByRole("radio", { name: /Dreaming of Electric Snow/ }).tap();
      await picker.waitFor({ state: "hidden" });
      await page.getByRole("dialog", { name: "Main", exact: true }).waitFor({ state: "hidden" });
      const album = page.getByRole("region", { name: `${title} player`, exact: true });
      await geometry(album);
      assert.equal(await album.getAttribute("data-dock"), "floating");
      assert.equal(await page.locator('[data-sound-compact="true"][hidden]').count(), 1);
      // The card makes way for the bar that goes up: the navigation stays in reach.
      await openStage();
      await page.getByRole("button", { name: "Open navigation", exact: true }).tap({ trial: true });
      await geometry(album);
      // The dock control is visible and reachable on a phone, and the drawer then holds a usable player.
      if (viewport.width === 390) {
        const dock = album.getByRole("button", { name: "Dock the player in the sidebar", exact: true });
        await geometry(dock, true);
        await dock.tap();
        const drawer = page.getByRole("dialog", { name: "Main", exact: true });
        await drawer.waitFor();
        await page.waitForFunction(() => document.querySelector('section[data-dock="docked"]'));
        const popOut = album.getByRole("button", { name: "Pop the player out of the sidebar", exact: true });
        await geometry(popOut, true);
        await geometry(album.getByRole("button", { name: "Pause Album", exact: true }), true);
        await page.screenshot({ path: join(shots, "phone-mounted-docked-390.png") });
        await popOut.tap();
        await drawer.waitFor({ state: "hidden" });
        await geometry(album);
        assert.equal(await album.getAttribute("data-dock"), "floating");
      }
      await page.screenshot({ path: join(shots, `phone-mounted-native-${viewport.width}.png`) });
      for (const action of ["Pause", "Play"]) {
        const button = album.getByRole("button", { name: `${action} Album`, exact: true });
        await geometry(button, true);
        await button.tap();
        await page.waitForFunction((expected) => window.albumFixture.playing === expected, action === "Play");
      }
      await page.evaluate(() => {
        Object.assign(window.albumFixture, { muted: true, effectiveGain: 0 });
        dispatchEvent(new Event("heinzel-album-change"));
      });
      await openPicker();
      await page.getByRole("button", { name: /Choose a soundscape.*Playing.*Muted/ }).waitFor();
      await page.screenshot({ path: join(shots, `phone-mounted-album-muted-${viewport.width}.png`) });
      await picker.getByRole("radio", { name: /^Fixture radio/ }).tap();
      await picker.waitFor({ state: "hidden" });
      await page.getByRole("dialog", { name: "Main", exact: true }).waitFor({ state: "hidden" });
      const radio = page.getByRole("region", { name: "Fixture radio player", exact: true });
      await geometry(radio);
      const iframe = radio.locator("iframe");
      await geometry(iframe);
      const box = await iframe.boundingBox();
      assert.ok(box.width >= 200 && box.height >= 200, "YouTube minimum geometry");
      const frame = await (await iframe.elementHandle()).contentFrame();
      await frame.waitForFunction(() => window.commands?.includes("playVideo"));
      for (const [action, command] of [
        ["Pause", "pauseVideo"],
        ["Play", "playVideo"],
      ]) {
        await openPicker();
        const button = picker.getByRole("button", { name: `${action} Fixture radio`, exact: true });
        await geometry(button, true);
        await frame.evaluate(() => {
          window.commands = [];
        });
        await button.tap();
        await frame.waitForFunction((command) => window.commands.includes(command), command);
        await page.keyboard.press("Escape");
        await closeDrawer();
        await geometry(radio);
      }
      assert.deepEqual(await page.evaluate(() => [window.albumFixture.playing, window.albumFixture.active]), [
        false,
        false,
      ]);
      assert.deepEqual(external, [], "unexpected external request (blocked)");
      await page.screenshot({ path: join(shots, `phone-mounted-${viewport.width}.png`) });
      evidence.push({ viewport, albumCalls: await page.evaluate(() => window.albumCalls), passed: true });
    } catch (error) {
      await page.screenshot({ path: join(shots, `phone-mounted-${viewport.width}-failure.png`) });
      throw error;
    } finally {
      await context.close();
    }
  }
  console.log(
    JSON.stringify({
      engine: `WebKit ${browser.version()}`,
      evidence,
      boundary: "trusted bridge and YouTube protocol fixtures; no device or real streaming",
    }),
  );
} finally {
  await browser.close();
}
