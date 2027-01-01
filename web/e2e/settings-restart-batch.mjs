// Settings that need a restart, in fresh Chromium and WebKit at desktop and phone sizes, against a synthetic backend:
// several changes collect in one bar, apply with one batch write and one restart, and closing with them asks first.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import axe from "axe-core";
import { chromium, webkit } from "playwright-core";
import { guardFixturePage, requestUrl, startFixture } from "./local-fixture.mjs";

const shots = process.argv[2] ?? "";
if (shots) mkdirSync(shots, { recursive: true });

const titles = [
  ["enabled", "Notifications"],
  ["draft", "Drafts ready for review"],
  ["heinzel", "A Heinzel finished"],
  ["failed", "Failed runs"],
  ["doctor", "Doctor findings"],
  ["release", "New releases"],
  ["plugin", "Plugin updates"],
  ["calendar", "Calendar reminders"],
  ["sound", "Play a sound with every notification on this computer"],
  ["native", "Native notifications"],
];
const settings = [
  ...titles.map(([key, title]) => ({
    section: "system.notify",
    key,
    value: true,
    default: true,
    source: "default",
    env: `HZ_SYSTEM_NOTIFY__${key.toUpperCase()}`,
    description: `${title}: whether hz tells you about it.`,
    json_schema: { type: "boolean", title },
  })),
  {
    section: "hz",
    key: "log_level",
    value: "INFO",
    default: "WARNING",
    source: "user",
    env: "HZ_LOG_LEVEL",
    description: "How much to log.",
    json_schema: { type: "string", title: "Log level", enum: ["DEBUG", "INFO", "WARNING"] },
  },
];
const report = {
  files: [{ scope: "user", path: "/home/fixture/.config/hz/config.toml", exists: true }],
  can_reveal: false,
  file_manager: "Finder",
  settings,
};

let instance = "first",
  restarts = 0,
  writes = [],
  provider = "waiting";
const unexpected = [];
const handler = (req, res, next) => {
  const url = requestUrl(req.url);
  if (!url.pathname.startsWith("/api/")) return next();
  res.setHeader("Content-Type", "application/json");
  const send = (body, status = 200) => {
    res.statusCode = status;
    res.end(JSON.stringify(body));
  };
  const path = url.pathname;
  if (path === "/api/system/ui/status") {
    return send([
      {
        id: "org:example",
        module: "org",
        refresh: 0,
        slots: {},
        item: {
          text: "Fixture status",
          toggle: {
            label: "Share this service",
            checked: provider === "ready",
            requested: provider === "waiting",
            enable: { call: { path: "/org/fixture-share", method: "POST", query: {}, read_only: false } },
            disable: {},
            apply_settings: provider === "waiting" ? { "org.fixture_share": true } : {},
          },
        },
      },
    ]);
  }
  if (path === "/api/org/fixture-share") {
    if (provider === "fail-once") {
      provider = "off";
      return send({ error: "Try the fixture again." }, 409);
    }
    provider = "waiting";
    return send(true);
  }
  if (path === "/api/system/config/show") return send(report);
  if (path === "/api/heinzel/workspaces") return send({ name: "Lisbon Studio", connections: [] });
  if (path === "/api/system/expert") return send({ expert: false, operations: {}, next: [] });
  if (path === "/api/system/ui/views" || path === "/api/system/ui/navigation") return send([]);
  if (path === "/api/system/plugin/list") return send([]);
  if (path === "/api/heinzel/tool-places") return send({ places: [], hidden: [] });
  if (path === "/api/system/config/set-many") {
    writes.push(url.searchParams.getAll("assign"));
    return send("/home/fixture/.config/hz/config.toml");
  }
  if (path === "/api/lifecycle") return send({ instance, version: "1.0.0", restartable: true });
  if (path === "/api/restart") {
    restarts++;
    if (provider === "waiting") provider = "ready";
    const retired = instance;
    instance = `${instance}-next`;
    return send({ restarting: true, instance: retired });
  }
  if (path === "/api/lifecycle/verify") return send({ instance, version: "1.0.0", matches: true, mismatched: [] });
  // Panels beside the settings (desktop notices, chat channels) may ask for more; reads get an empty answer.
  if (req.method === "GET") return send({ error: "not in this fixture" }, 404);
  unexpected.push(`${req.method} ${path}`);
  return send({ error: "unexpected request" }, 500);
};

async function audit(page, selector) {
  await page.evaluate(axe.source);
  return page.evaluate(async (selector) => {
    const result = await window.axe.run(document.querySelector(selector), {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    });
    return result.violations.map((violation) => `${violation.id}: ${violation.nodes.map((n) => n.target).join(" ")}`);
  }, selector);
}

/** Every rectangle inside the viewport, the dialog without sideways overflow, and touch targets of 24px at least. */
async function fits(page, locator, label) {
  const viewport = page.viewportSize();
  const box = await locator.boundingBox();
  assert.ok(box, `${label} is drawn`);
  assert.ok(box.x >= -1 && box.y >= -1, `${label} starts inside the viewport`);
  assert.ok(box.x + box.width <= viewport.width + 1, `${label} fits the width (${box.x + box.width})`);
  assert.ok(box.y + box.height <= viewport.height + 1, `${label} fits the height (${box.y + box.height})`);
  for (const button of await locator.getByRole("button").all()) {
    const target = await button.boundingBox();
    if (!target) continue;
    assert.ok(
      target.height >= 24 && target.width >= 24,
      `${label}: a button is at least 24px (${JSON.stringify(target)})`,
    );
    assert.ok(target.x + target.width <= viewport.width + 1, `${label}: a button fits the width`);
  }
  const sizing = await page
    .getByRole("dialog", { name: "Settings", exact: true })
    .evaluate((element) => ({ width: element.clientWidth, content: element.scrollWidth }));
  assert.ok(sizing.content <= sizing.width + 1, `${label}: no sideways overflow in Settings`);
}

const { server, origin, denied } = await startFixture(handler, "settings-restart-batch");
const outcomes = [];
try {
  for (const [name, engine] of [
    ["chromium", chromium],
    ["webkit", webkit],
  ]) {
    for (const [size, options] of [
      ["desktop", { viewport: { width: 1280, height: 800 } }],
      ["phone", { viewport: { width: 390, height: 844 }, isMobile: name === "chromium", hasTouch: true }],
      ["ipad-split", { viewport: { width: 507, height: 768 }, isMobile: name === "chromium", hasTouch: true }],
      ["ipad", { viewport: { width: 768, height: 1024 }, isMobile: name === "chromium", hasTouch: true }],
      ["phone-landscape", { viewport: { width: 844, height: 390 }, isMobile: name === "chromium", hasTouch: true }],
    ]) {
      instance = "first";
      restarts = 0;
      writes = [];
      provider = "off";
      const browser = await engine.launch();
      const context = await browser.newContext(options);
      const page = await context.newPage();
      const shot = (what) =>
        shots ? page.screenshot({ path: join(shots, `${name}-${size}-${what}.png`) }) : Promise.resolve();
      let guards = { blocked: [], errors: [] };
      try {
        guards = await guardFixturePage(page, origin);
        await page.addInitScript(() => sessionStorage.setItem("hz.token", "fixture-token"));
        await page.goto(`${origin}/e2e/settings-restart-batch.html`);
        const dialog = page.getByRole("dialog", { name: "Settings", exact: true });
        const search = dialog.getByRole("searchbox", { name: "Filter settings" });
        await dialog.getByText("Workspace · Lisbon Studio", { exact: true }).waitFor();
        await dialog.getByRole("region", { name: "Preferences", exact: true }).waitFor();
        await shot("overview");
        const picker = dialog.getByRole("combobox", { name: "Settings page" });
        const nav = dialog.getByRole("navigation", { name: "Settings" });
        const open = async (id, name) => {
          if (await picker.isVisible()) await picker.selectOption(id);
          else if (await nav.isVisible()) await nav.getByRole("button", { name, exact: true }).click();
          else await dialog.getByRole("button", { name, exact: true }).click();
        };
        await open("connectors", "Connectors");
        await dialog.getByRole("heading", { name: "Connectors", exact: true }).waitFor();
        assert.equal(await search.isVisible(), true);
        await shot("connectors");
        if (await picker.isVisible()) assert.equal(await picker.locator("optgroup").count(), 4);
        await search.fill("level log");
        assert.equal(await picker.isVisible(), false);
        const result = dialog.getByRole("button", { name: "Open Log level in Configuration files", exact: true });
        await result.waitFor();
        await shot("search");
        await result.click();
        assert.equal(await dialog.getByLabel("Log level", { exact: true }).count(), 1);
        assert.equal(await page.evaluate(() => document.activeElement?.getAttribute("data-setting")), "hz.log_level");
        await open("appearance", "Appearance");
        const system = dialog.getByRole("radio", { name: "Match the system", exact: true });
        await system.focus();
        await page.keyboard.press("ArrowRight");
        const light = dialog.getByRole("radio", { name: "Light", exact: true });
        assert.equal(await light.getAttribute("aria-checked"), "true");
        if (options.hasTouch) {
          const target = await light.boundingBox();
          assert.ok(target.width >= 44 && target.height >= 44);
        }
        await shot("appearance");
        await open("notifications", "Notifications");
        const drafts = dialog.getByRole("switch", { name: "Drafts ready for review" });
        await drafts.waitFor({ timeout: 20000 });
        await drafts.click();
        await dialog.getByRole("switch", { name: "Failed runs" }).click();
        const bar = dialog.getByRole("region", {
          name: "Drafts ready for review and Failed runs waiting for restart.",
        });
        await bar.waitFor();
        assert.equal(await drafts.getAttribute("aria-checked"), "false");
        assert.equal(await dialog.getByText("Applies after restart").count(), 2);
        assert.equal(
          await page.locator("[data-settings-restart-live]").textContent(),
          "Drafts ready for review and Failed runs waiting for restart.",
        );
        await fits(page, bar, "the restart bar");
        // The bar stays in view while the settings scroll under it.
        await page.locator("[data-settings-content]").evaluate((element) => element.scrollTo(0, element.scrollHeight));
        await fits(page, bar, "the restart bar after scrolling");
        await shot("pending");

        assert.deepEqual(await bar.getByRole("button").allTextContents(), ["Discard", "Restart now"]);
        assert.deepEqual(await audit(page, '[role="dialog"]'), []);

        // A change on another page joins the same bar.
        await open("files", "Configuration files");
        await dialog.getByRole("combobox", { name: "Log level" }).selectOption("DEBUG");
        await dialog.getByRole("region", { name: /^Drafts.*and Log level waiting/ }).waitFor();
        await dialog.getByRole("combobox", { name: "Log level" }).selectOption("INFO");
        await dialog
          .getByRole("region", { name: "Drafts ready for review and Failed runs waiting for restart." })
          .waitFor();
        await bar.getByText("Review changes").click();
        const discardOne = bar.getByRole("button", { name: "Discard change to Failed runs" });
        await discardOne.waitFor();
        if (options.hasTouch) {
          for (const control of [bar.getByText("Review changes"), discardOne]) {
            const target = await control.boundingBox();
            assert.ok(target.width >= 44 && target.height >= 44);
          }
        }
        await shot("joined");
        await bar.getByText("Review changes").click();

        // Closing asks; Choosing the next restart leaves them waiting when Settings opens again.
        await dialog.getByRole("button", { name: "Close settings" }).click();
        const ask = dialog.getByRole("alertdialog", { name: "Restart for your changes?" });
        await ask.waitFor();
        assert.equal(await ask.getByText("Changes for Lisbon Studio").count(), 1);
        assert.equal(await ask.getByRole("listitem").count(), 2);
        for (const setting of ["Drafts ready for review", "Failed runs"]) {
          assert.equal(await ask.getByText(setting, { exact: true }).count(), 1);
        }
        assert.equal(await ask.getByText("Notifications · Turn off").count(), 2);
        await fits(page, ask, "the close question");
        assert.deepEqual(await audit(page, '[role="dialog"]'), []);
        await shot("close-question");
        await ask.getByRole("button", { name: "Use at next restart" }).click();
        await page.getByRole("button", { name: "Open settings" }).click();
        await dialog
          .getByRole("region", { name: "Drafts ready for review and Failed runs waiting for restart." })
          .waitFor();
        assert.equal(writes.length, 0);
        assert.equal(restarts, 0);

        // A restart from Web server includes the same retained changes in its confirmation.
        await open("web-server", "Web server");
        await dialog.getByRole("button", { name: "Restart web server", exact: true }).click();
        const restartQuestion = dialog.getByRole("alertdialog", { name: "Restart web server" });
        await restartQuestion.getByText("Changes for Lisbon Studio").waitFor();
        for (const setting of ["Drafts ready for review", "Failed runs"]) {
          assert.equal(await restartQuestion.getByText(setting, { exact: true }).count(), 1);
        }
        assert.equal(writes.length, 0);
        assert.equal(restarts, 0);
        assert.equal(await dialog.getByRole("button", { name: "Restart web server", exact: true }).count(), 1);
        await dialog.getByRole("button", { name: "Restart now", exact: true }).waitFor({ state: "hidden" });
        assert.equal(await restartQuestion.getByText("Notifications · Turn off").count(), 2);
        await shot("web-server-confirmation");
        await restartQuestion.getByRole("button", { name: "Cancel", exact: true }).click();

        // One write with both changes, then one restart.
        const again = dialog.getByRole("region", {
          name: "Drafts ready for review and Failed runs waiting for restart.",
        });
        await again.getByRole("button", { name: "Restart now", exact: true }).click();
        assert.equal(await dialog.getByRole("alertdialog").count(), 0);
        await page
          .locator("[data-settings-restart-live]")
          .filter({ hasText: "Done. Your changes are in effect." })
          .waitFor({ timeout: 30000 });
        assert.equal(await dialog.getByRole("region", { name: /waiting for restart\.$/ }).count(), 0);
        assert.deepEqual(writes, [["system.notify.draft=false", "system.notify.failed=false"]]);
        assert.equal(restarts, 1);
        await shot("applied");
        if (size === "desktop" || size === "phone" || size === "ipad") {
          provider = size === "desktop" ? "waiting" : size === "phone" ? "off" : "fail-once";
          await open("notifications", "Notifications");
          await dialog.getByRole("switch", { name: "Drafts ready for review" }).click();
          await open("you", "You");
          const providerRestart = dialog.getByRole("button", { name: "Restart hz", exact: true });
          if (size === "desktop") await providerRestart.click();
          else {
            await dialog.getByRole("switch", { name: "Share this service" }).click();
            if (size === "ipad") await dialog.getByRole("button", { name: "Try again", exact: true }).click();
          }
          const question = page.getByRole("dialog", { name: "Restart now?", exact: true });
          await question.getByText("Changes for Lisbon Studio").waitFor();
          assert.equal(await question.getByText("Drafts ready for review", { exact: true }).count(), 1);
          assert.equal(await question.getByText("Notifications · Turn off", { exact: true }).count(), 1);
          assert.equal(writes.length, 1, "the provider confirmation has not written the next batch");
          assert.equal(restarts, 1, "the provider confirmation has not restarted again");
          await shot("provider-restart-confirmation");
          await question.getByRole("button", { name: "Cancel", exact: true }).click();
          assert.equal(writes.length, 1, "cancel leaves the batch waiting");
          assert.equal(restarts, 1, "cancel leaves the server running");
          await providerRestart.click();
          await question.getByRole("button", { name: "Restart hz", exact: true }).click();
          await page.getByRole("dialog", { name: "Done. Your changes are in effect.", exact: true }).waitFor();
          assert.deepEqual(writes, [
            ["system.notify.draft=false", "system.notify.failed=false"],
            ["system.notify.draft=false"],
          ]);
          assert.equal(restarts, 2, "provider confirmation restarts exactly once");
        }
        assert.deepEqual(guards.blocked, []);
        assert.deepEqual(guards.errors, []);
        outcomes.push({ browser: name, size, writes: writes.length, restarts });
      } catch (error) {
        console.error(JSON.stringify({ browser: name, size, writes, restarts, unexpected, errors: guards.errors }));
        await shot("failure").catch(() => undefined);
        throw error;
      } finally {
        await context.close();
        await browser.close();
      }
    }
  }
  assert.deepEqual(unexpected, []);
  assert.deepEqual(denied, []);
  console.log(JSON.stringify({ outcomes, unexpected, denied }));
} finally {
  await server.close();
}
