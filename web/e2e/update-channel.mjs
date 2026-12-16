// The update channel (bead 51mra) in fresh Chromium at phone and desktop width, on fixed facts: Settings → Updates
// offers Stable (default) and Edge as one choice, says what Edge takes today, asks before switching to Edge, saves
// only an allowed value through `hz system config set`, says a failed save plainly; the Updates pane names the
// channel with a way to change it. Nothing is installed; the fixtures answer every call.
// Arguments: [directory for screenshots] [file prefix, default "new"] [--shots-only: no assertions, for another tree]
// [--theme=FILE: the answer of `hz system theme list --json`, for the Paper look].
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const args = process.argv.slice(2).filter((arg) => !arg.startsWith("--"));
const shotsOnly = process.argv.includes("--shots-only");
const [shots, prefix = "new"] = args;
if (shots) mkdirSync(shots, { recursive: true });
const themeFile = process.argv.find((arg) => arg.startsWith("--theme="))?.slice(8);
const themes = themeFile
  ? (() => {
      const list = JSON.parse(readFileSync(themeFile, "utf8"));
      return {
        selected: "paper",
        themes: list.themes.map((theme) => ({ ...theme, selected: theme.name === "paper" })),
      };
    })()
  : null;

const EDGE_SAYS =
  "Edge also takes release candidates and edge plugins before the full tests; you can switch back any time.";
const NONE = "Edge today: the newest release, 0.9.94; no newer release candidate.";
const STAYS = "You have release candidate 0.9.95rc1. It stays until Stable is as new; nothing is downgraded.";
const EDGE_ASK =
  "On Edge, Heinzelmännchen installs new release candidates by itself once they have passed their acceptance tests and are old enough, at most one an hour. The desktop app does not update by itself on Edge: you update it in the Updates pane.";
const VIEWPORTS = [
  ["phone", { width: 375, height: 812 }, true],
  ["desktop", { width: 1280, height: 800 }, false],
];
const MODES = ["light", "dark"];

const server = await journeyServer("update-channel");
await server.listen();
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const origin = `http://127.0.0.1:${address.port}`;
const browser = await chromium.launch();
const seen = [];

/** A fixture harness page (never the app: it has no setup dialog), `channel` for Settings, `panel` for the pane. */
async function open(harness, query, viewport, mobile, mode) {
  const page = await browser.newPage({
    viewport,
    isMobile: mobile,
    hasTouch: mobile,
    deviceScaleFactor: 2,
    colorScheme: mode,
  });
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  await page.addInitScript(
    ([list, chosen]) => {
      if (list) Object.assign(window, { hzFixtureThemes: list });
      localStorage.setItem("hz.theme", chosen);
    },
    [themes, mode],
  );
  if (harness === "panel") await page.goto(`${origin}/e2e/update-panel.html?${query}`);
  else await page.goto(`${origin}/e2e/update-channel.html?${query}`);
  // The app's shell applies the mode; a fixture has no shell, so the page gets it as the shell would set it.
  await page.evaluate((chosen) => {
    document.documentElement.classList.toggle("dark", chosen === "dark");
    document.documentElement.style.colorScheme = chosen;
  }, mode);
  return { page, errors };
}

const settle = (page) =>
  page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));

async function shot(page, name) {
  if (!shots) return;
  await settle(page);
  await page.screenshot({ path: join(shots, `${prefix}-${name}.png`) });
  seen.push(name);
}

const radio = (page, name) => page.getByRole("radio", { name, exact: true });
const writes = (page) => page.evaluate(() => window.hzWrites);

try {
  for (const [size, viewport, mobile] of VIEWPORTS) {
    for (const mode of MODES) {
      const tag = `${size}-${mode}`;
      // Settings: the main tree keeps the channel under Configuration files, this one under Updates.
      const section = shotsOnly ? "files" : "updates";
      {
        const { page, errors } = await open("channel", `section=${section}`, viewport, mobile, mode);
        const title = page.getByText("Update channel", { exact: true }).first();
        await title.waitFor({ timeout: 15000 });
        await title.scrollIntoViewIfNeeded();
        if (!shotsOnly) {
          await radio(page, "Stable").waitFor();
          assert.equal(
            await radio(page, "Stable").getAttribute("aria-checked"),
            "true",
            `${tag} Stable is the default`,
          );
          assert.equal(await radio(page, "Edge").getAttribute("aria-checked"), "false", `${tag} Edge not chosen`);
          // Main is set by a command, never offered to someone who is not on it.
          assert.equal(await page.getByRole("radio", { name: "Main branch" }).count(), 0, `${tag} no Main`);
          await page.getByText(EDGE_SAYS).waitFor();
          await page.getByText(NONE).waitFor();
          assert.deepEqual(await writes(page), [], `${tag} opening Settings saves nothing`);
          const box = await page.getByRole("radiogroup", { name: "Update channel" }).boundingBox();
          assert(box && box.x >= 0 && box.x + box.width <= viewport.width, `${tag} the choice fits the width`);
          if (mobile) assert(box.height >= 44, `${tag} the choice takes a 44 px touch`);
        } else await page.waitForTimeout(1500);
        await shot(page, `settings-${tag}`);
        if (!shotsOnly) {
          // Edge asks first; Cancel changes nothing.
          await radio(page, "Edge").click();
          const ask = page.getByRole("alertdialog", { name: "Switch to Edge?" });
          await ask.waitFor();
          await ask.getByText("Nothing installs now.").waitFor();
          await ask.getByText(EDGE_ASK).waitFor();
          assert.equal(
            await ask.getByText(EDGE_SAYS).count(),
            0,
            `${tag} the question does not repeat the lines above`,
          );
          await ask.scrollIntoViewIfNeeded();
          await shot(page, `settings-confirm-${tag}`);
          await ask.getByRole("button", { name: "Cancel" }).click();
          assert.deepEqual(await writes(page), [], `${tag} Cancel saves nothing`);
          assert.equal(await radio(page, "Stable").getAttribute("aria-checked"), "true", `${tag} still Stable`);
          await radio(page, "Edge").click();
          await page.getByRole("alertdialog").getByRole("button", { name: "Switch to Edge" }).click();
          await page.getByText("Saved. The next update check uses Edge.").waitFor();
          assert.deepEqual(await writes(page), [["hz.update_channel", "edge"]], `${tag} one save, of edge`);
          await radio(page, "Edge").and(page.locator('[aria-checked="true"]')).waitFor();
          // On Edge the row keeps saying it, outside the question.
          assert.equal(await page.getByRole("alertdialog").count(), 0, `${tag} the question closed`);
          await page.getByText(EDGE_ASK).waitFor();
          await page.getByRole("radiogroup", { name: "Update channel" }).scrollIntoViewIfNeeded();
          await shot(page, `settings-saved-${tag}`);
          // Back to Stable is safe: no question, saved at once.
          await radio(page, "Stable").click();
          await page.getByText("Saved. The next update check uses Stable.").waitFor();
          assert.deepEqual(await writes(page), [
            ["hz.update_channel", "edge"],
            ["hz.update_channel", "stable"],
          ]);
        }
        assert.deepEqual(errors, [], `${tag} settings page errors`);
        await page.close();
      }
      if (!shotsOnly) {
        // A failed save says so in plain words and leaves the channel as it was.
        const { page } = await open("channel", "fail=1&edge=rc", viewport, mobile, mode);
        await page.getByText("Edge today: release candidate 0.9.95rc1.").waitFor();
        await radio(page, "Edge").click();
        await page.getByRole("alertdialog").getByRole("button", { name: "Switch to Edge" }).click();
        const alert = page.getByRole("alert").filter({ hasText: "Couldn't save the update channel:" });
        await alert.waitFor();
        assert.match(await alert.textContent(), /could not be written\. Nothing changed\.$/);
        assert.equal(
          await radio(page, "Stable").getAttribute("aria-checked"),
          "true",
          `${tag} failed save keeps Stable`,
        );
        await alert.scrollIntoViewIfNeeded();
        await shot(page, `settings-failed-${tag}`);
        await page.close();
        // Set in the environment: shown, not changeable here.
        const fixed = await open("channel", "env=1", viewport, mobile, mode);
        await fixed.page.getByText("Set by HZ_UPDATE_CHANNEL on this computer; change it there.").waitFor();
        assert.equal(await radio(fixed.page, "Edge").isDisabled(), true, `${tag} env-set channel is not clickable`);
        await fixed.page.close();
        // Back on Stable with a release candidate installed: it stays, nothing is downgraded.
        const back = await open("channel", "installed=rc", viewport, mobile, mode);
        const line = back.page.getByText(STAYS);
        await line.waitFor();
        await line.scrollIntoViewIfNeeded();
        await shot(back.page, `settings-stays-${tag}`);
        await back.page.close();
      }
      // The Updates pane: collapsed (details closed) and expanded (details open), on Stable and on Edge.
      for (const [name, query, channel] of [
        ["pane", "state=A", "Stable"],
        ["pane-details", "state=C&details=1", "Stable"],
        ["pane-edge", "state=edge&edge=rc", "Edge"],
      ]) {
        const { page, errors } = await open("panel", `${query}&open=1`, viewport, mobile, mode);
        const pane = page.locator("[data-footer-pane]");
        await pane.waitFor();
        if (!shotsOnly) {
          await pane.getByText(`Channel: ${channel}`, { exact: true }).waitFor();
          const change = pane.getByRole("button", { name: "Change update channel" });
          assert.equal((await change.textContent())?.trim(), "Change", `${tag} ${name} the way to Settings has words`);
          await pane
            .getByText(channel === "Edge" ? "Edge today: release candidate 0.9.95rc1." : NONE)
            .first()
            .waitFor();
          const box = await pane.boundingBox();
          assert(box && box.x >= 0 && box.x + box.width <= viewport.width, `${tag} ${name} fits the width`);
          if (mobile) {
            const link = await change.boundingBox();
            assert(link && link.height >= 44, `${tag} ${name} Change takes a 44 px touch`);
          }
        } else await page.waitForTimeout(1500);
        await shot(page, `${name}-${tag}`);
        assert.deepEqual(errors, [], `${tag} ${name} page errors`);
        await page.close();
      }
    }
  }
} finally {
  await browser.close();
  await server.close();
}
console.log(JSON.stringify({ shots: seen.length, asserted: !shotsOnly }));
