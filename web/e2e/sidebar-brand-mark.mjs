// The sidebar header's team mark (a theme's 24 px square logo beside the team name) sits on the navigation's icon
// column, in the open sidebar and in the collapsed rail, light and dark, desktop and phone, against a synthetic
// backend. The mark's centre x equals the first icon's centre x within 0.5 px; the name keeps a gap from the mark.
// Engine: PLAYWRIGHT_BROWSER=webkit, else Chromium. Usage: node e2e/sidebar-brand-mark.mjs [SCREENSHOT_DIR]
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { guardFixturePage, requestUrl, startFixture } from "./local-fixture.mjs";

// Screenshots land under the temp folder in a directory named by the argument, never at a path it spells out.
const shots = process.argv[2] ? join(tmpdir(), basename(process.argv[2])) : "";
if (shots) mkdirSync(shots, { recursive: true });
const engine = process.env.PLAYWRIGHT_BROWSER === "webkit" ? webkit : chromium;

const mark = `data:image/svg+xml,${encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="11" fill="#0f766e"/></svg>',
)}`;
const colours = (dark) => ({
  accent: dark ? "#2a2a2a" : "#ebebeb",
  accent_foreground: dark ? "#ececec" : "#1a1a1a",
  background: dark ? "#181818" : "#ffffff",
  bad: "#b4372d",
  border: dark ? "#333333" : "#e4e4e4",
  card: dark ? "#181818" : "#ffffff",
  foreground: dark ? "#ececec" : "#1a1a1a",
  icon: dark ? "#aaaaaa" : "#5c5c5c",
  input: dark ? "#181818" : "#ffffff",
  muted: dark ? "#222222" : "#f2f2f2",
  muted_foreground: "#6b6b6b",
  ok: "#1f7444",
  popover: dark ? "#181818" : "#ffffff",
  primary: "#0f766e",
  primary_foreground: "#ffffff",
  ring: "#0f766e",
  sidebar: dark ? "#1f1f1f" : "#f3f3f3",
  warn: "#8a5c00",
});
const snow = {
  name: "snow",
  title: "Snow",
  module: "snow",
  plugin: "heinzel-snow",
  selected: true,
  light: colours(false),
  dark: colours(true),
  font_sans: "system-ui, sans-serif",
  font_mono: "ui-monospace, monospace",
  font_size: "15px",
  font_size_small: "13px",
  icon_size: "18px",
  row_height: "36px",
  radius: "0.75rem",
  radius_control: "0.5rem",
  border_width: "1px",
  heading_weight: 600,
  heading_tracking: "0",
  spacing: "0.25rem",
  mark_beside_team_name: true,
  show_branding_bar: false,
  logo: { light: mark, dark: mark, mark, alt: "Snow", height: "28px" },
};
const setting = (section, key, value) => ({
  section,
  key,
  value,
  default: value,
  source: "default",
  env: `HZ_${section}_${key}`.toUpperCase().replaceAll(".", "__"),
  description: key,
  json_schema: { type: typeof value === "boolean" ? "boolean" : "string", title: key },
});
const config = {
  files: [],
  can_reveal: false,
  file_manager: "Finder",
  settings: [setting("team", "name", "Frostwerk"), setting("system.theme", "show_team_name", true)],
};

const handler = (req, res, next) => {
  const url = requestUrl(req.url);
  if (!url.pathname.startsWith("/api/")) return next();
  res.setHeader("Content-Type", "application/json");
  const send = (body, status = 200) => {
    res.statusCode = status;
    res.end(JSON.stringify(body));
  };
  const path = url.pathname;
  if (path === "/api/system/config/show") return send(config);
  if (path === "/api/system/theme/list")
    return send({ selected: "snow", themes: [snow], conflicts: [], note: null, next: [] });
  if (path === "/api/system/expert")
    return send({
      expert: false,
      operations: [
        { module: "heinzel", operation: "list", audience: "everyday" },
        { module: "graph", operation: "graph", audience: "everyday" },
      ],
      next: [],
    });
  if (path === "/api/system/ui/views" || path === "/api/system/ui/navigation") return send([]);
  return send({ error: "not in this fixture" }, 404);
};

/** Centre x of the team mark (open) or the theme mark (rail) and of the first icon of the navigation below it. */
const measure = (page, rail) =>
  page.evaluate((rail) => {
    const centre = (element) => {
      const box = element.getBoundingClientRect();
      return { x: box.x + box.width / 2, left: box.left, right: box.right };
    };
    const aside = document.querySelector("aside");
    const markElement = rail
      ? aside.querySelector("button[aria-expanded] img")
      : aside.querySelector('[data-testid="team-mark"]');
    const iconElement = rail
      ? aside.querySelector('a[aria-label="Today"] svg')
      : aside.querySelector('nav[aria-label="Main"] ul > li a svg');
    const name = aside.querySelector('[data-testid="team-mark"] + span');
    return {
      mark: markElement && centre(markElement),
      icon: iconElement && centre(iconElement),
      name: name && centre(name),
    };
  }, rail);

const { server, origin, denied } = await startFixture(handler, "sidebar-brand-mark");
const outcomes = [];
try {
  for (const [size, options] of [
    ["desktop", { viewport: { width: 1280, height: 800 } }],
    ["phone", { viewport: { width: 390, height: 844 }, isMobile: engine === chromium, hasTouch: true }],
  ]) {
    for (const scheme of ["light", "dark"]) {
      const browser = await engine.launch();
      const context = await browser.newContext({ ...options, colorScheme: scheme, serviceWorkers: "block" });
      const page = await context.newPage();
      const guards = await guardFixturePage(page, origin);
      try {
        await page.addInitScript(() => sessionStorage.setItem("hz.token", "fixture-token"));
        await page.goto(`${origin}/e2e/sidebar-brand-mark.html`);
        await page.getByTestId("team-mark").waitFor({ timeout: 20000 });
        await page.waitForFunction(() => document.querySelector('[data-testid="team-mark"]').naturalWidth > 0);
        const open = await measure(page, false);
        assert.ok(open.mark && open.icon, `${size} ${scheme}: mark and icon are drawn`);
        assert.ok(
          Math.abs(open.mark.x - open.icon.x) <= 0.5,
          `${size} ${scheme}: mark centre ${open.mark.x} on icon centre ${open.icon.x}`,
        );
        assert.ok(open.name.left - open.mark.right >= 6, `${size} ${scheme}: the name keeps a gap from the mark`);
        if (shots)
          await page.screenshot({
            path: join(shots, `${size}-${scheme}-open.png`),
            clip: { x: 0, y: 0, width: 300, height: 200 },
          });

        await page.getByRole("button", { name: "Collapse navigation" }).click();
        await page.locator('aside a[aria-label="Today"]').waitFor();
        const rail = await measure(page, true);
        assert.ok(rail.mark && rail.icon, `${size} ${scheme}: the rail's mark and icon are drawn`);
        assert.ok(
          Math.abs(rail.mark.x - rail.icon.x) <= 0.5,
          `${size} ${scheme}: rail mark centre ${rail.mark.x} on icon centre ${rail.icon.x}`,
        );
        if (shots)
          await page.screenshot({
            path: join(shots, `${size}-${scheme}-rail.png`),
            clip: { x: 0, y: 0, width: 100, height: 200 },
          });
        assert.deepEqual(guards.blocked, []);
        assert.deepEqual(guards.errors, []);
        outcomes.push({ size, scheme, open, rail });
      } finally {
        await context.close();
        await browser.close();
      }
    }
  }
  assert.deepEqual(denied, []);
  console.log(JSON.stringify(outcomes));
} finally {
  await server.close();
}
