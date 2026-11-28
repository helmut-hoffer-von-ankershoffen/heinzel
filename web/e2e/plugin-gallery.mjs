// Synthetic metadata exercises the real Plugins UI without fetching a public repository or provider.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const require = createRequire(import.meta.url);
const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const revision = "a".repeat(40);
const imageBase = `https://raw.githubusercontent.com/fictional-lab/harbor/${revision}/`;
const uiImage = readFileSync(new URL("../../docs/assets/web/home.png", import.meta.url));
const cliImage = readFileSync(new URL("../../docs/assets/demo.png", import.meta.url));
const specification = `heinzel-harbor @ git+https://github.com/fictional-lab/harbor@${revision}`;

export async function contributeGallery(page, fixtureOrigin = "**") {
  const requests = { metadata: 0, images: 0, external: [] };
  await page.route(`${fixtureOrigin}/api/system/plugin/search**`, (route) =>
    route.fulfill({
      json: {
        plugins: [
          {
            name: "heinzel-harbor",
            short_name: "harbor",
            description: "Fictional gallery fixture.",
            install_spec: specification,
            repository_url: "https://github.com/fictional-lab/harbor",
            source: "github",
            community: true,
            private_repository: false,
            stars: 0,
            installed: false,
          },
        ],
        warnings: [],
      },
    }),
  );
  await page.route(`${fixtureOrigin}/api/system/plugin/showcase?*`, (route) => {
    if (new URL(route.request().url()).searchParams.get("spec") !== specification) {
      return route.fulfill({ json: { screenshots: [], soundscapes: [] } });
    }
    requests.metadata++;
    return route.fulfill({
      json: {
        title: "Harbor",
        revision,
        notice: "Screenshots remain available. Soundscape discovery is incomplete in this fixture.",
        screenshots: [
          { surface: "ui", caption: "Harbor UI preview", url: `${imageBase}ui.png` },
          { surface: "cli", caption: "Harbor CLI preview", url: `${imageBase}cli.png` },
        ],
        soundscapes: [{ title: "Harbor tide", url: "https://www.youtube.com/watch?v=abcdefghijk" }],
      },
    });
  });
  await page.route(`${imageBase}**`, (route) => {
    requests.images++;
    return route.fulfill({
      contentType: "image/png",
      body: route.request().url().endsWith("cli.png") ? cliImage : uiImage,
    });
  });
  page.on("request", (request) => {
    if (/youtube/.test(request.url())) requests.external.push(request.url());
  });
  return requests;
}

export async function exercisePluginGallery(page, requests, shots, name) {
  const dialog = page.getByRole("dialog", { name: "Settings", exact: true });
  await dialog.getByRole("tab", { name: "Discover", exact: true }).click();
  const button = dialog.getByRole("button", { name: "Screenshots for Harbor", exact: true });
  await button.waitFor();
  const label = await dialog.getByText("Harbor", { exact: true }).boundingBox();
  assert.ok(label && label.width >= 48, "Plugin names must remain readable beside their installation controls");
  const install = await dialog.getByRole("button", { name: "Install", exact: true }).boundingBox();
  const bounds = await dialog.boundingBox();
  assert.ok(install && bounds && install.x >= bounds.x && install.x + install.width <= bounds.x + bounds.width);
  const gallery = dialog.getByRole("region", { name: "Screenshot gallery: Harbor", exact: true });
  // The chooser's thumbnails; the large preview above them opens the same full-size viewer under the same name.
  const chooser = gallery.getByRole("list", { name: "Choose a screenshot", exact: true });
  const ui = chooser.getByRole("button", { name: "Open full size: Harbor UI preview", exact: true });
  const cli = chooser.getByRole("button", { name: "Open full size: Harbor CLI preview", exact: true });
  await ui.scrollIntoViewIfNeeded();
  await ui.locator("img").evaluate((element) => element.decode()); // decorative (alt=""), so no img role
  assert.ok(requests.metadata >= 1, "Thumbnails load without opening the gallery");
  await page.screenshot({ path: join(shots, `${name}-plugin-gallery-ui.png`) });

  const originalUrl = page.url();
  const originalPages = page.context().pages().length;
  await cli.focus();
  await page.keyboard.press("Space");
  const viewer = page.getByRole("dialog", { name: "Harbor CLI preview", exact: true });
  await viewer.getByRole("img").evaluate((element) => element.decode());
  const fullscreen = await viewer.evaluate((element) => {
    const bounds = element.getBoundingClientRect();
    return (
      element.matches(":modal") && bounds.width >= window.innerWidth - 1 && bounds.height >= window.innerHeight - 1
    );
  });
  assert.equal(fullscreen, true);
  assert.equal(page.url(), originalUrl);
  assert.equal(page.context().pages().length, originalPages);
  await page.screenshot({ path: join(shots, `${name}-plugin-gallery-fullscreen.png`) });
  await page.keyboard.press("Escape");
  await viewer.waitFor({ state: "hidden" });
  assert.equal(await cli.evaluate((element) => document.activeElement === element), true);
  assert.equal(
    await gallery
      .getByText("Screenshots remain available. Soundscape discovery is incomplete in this fixture.", { exact: true })
      .count(),
    1,
  );
  assert.equal(
    await gallery.getByRole("link", { name: /Harbor tide/ }).getAttribute("href"),
    "https://www.youtube.com/watch?v=abcdefghijk",
  );
  assert.equal(await gallery.locator("iframe").count(), 0, "A soundscape link must not load a player");
  assert.deepEqual(requests.external, [], "YouTube must not receive a request before a deliberate visit");
  const content = dialog.locator("[data-settings-content]");
  const sizing = await content.evaluate((element) => ({ width: element.clientWidth, scroll: element.scrollWidth }));
  assert.ok(sizing.scroll <= sizing.width + 1, `Gallery overflows its settings pane: ${JSON.stringify(sizing)}`);
  const target = await cli.boundingBox();
  assert.ok(target && target.width >= 24 && target.height >= 24, "Screenshot chooser needs usable touch targets");
  await page.evaluate(axeSource);
  const violations = await gallery.evaluate(
    async (element) =>
      (
        await window.axe.run(element, {
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
        })
      ).violations,
  );
  assert.deepEqual(
    violations.map((item) => `${item.id}: ${item.help}`),
    [],
  );
  await page.screenshot({ path: join(shots, `${name}-plugin-gallery.png`) });
  await button.click();
  await gallery.waitFor({ state: "hidden" });
  await dialog.getByRole("tab", { name: "Installed", exact: true }).click();
}
