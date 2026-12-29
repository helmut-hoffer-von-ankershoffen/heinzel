// Settings > Places with places somebody named: the real pane with a made-up hz, in Chromium and WebKit on a phone (with
// taps) and a desk, light and dark. Every state is looked at with axe, for its width and for targets of a finger; one
// place gets another name and distance, one that a task needs is forgotten and brought back, and an app asks for more.
// HZ_PAGE_PICTURES: a folder for pictures; the first argument: engines and widths, such as `webkit-390`.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { scaled } from "./timing.mjs";
import { journeyServer } from "./vite-server.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const pictures = process.env.HZ_PAGE_PICTURES;
const only = process.argv[2]?.split(",");
if (pictures) mkdirSync(pictures, { recursive: true });

const ago = (hours) => new Date(Date.now() - hours * 3_600_000).toISOString();
const lisbon = {
  latitude: 38.72,
  longitude: -9.14,
  town: "Lisbon",
  region: "Lisbon",
  country: "Portugal",
  near: false,
};
const WHERE = {
  you: {
    note: "Lisbon, Portugal, measured just now on this device.",
    place: { ...lisbon, at: ago(0) },
    zone: "Europe/Lisbon",
  },
  workspace: { note: "Porto, Portugal, set by hand.", place: null, zone: "Europe/Lisbon" },
  together: false,
  tell_others: false,
  devices: [{ id: "own", name: "this device", this: true, know: true, jobs: true, used: ago(0) }],
};
const place = (id, name, km, where, more = {}) => ({
  id,
  name,
  km,
  where,
  rough: false,
  point: `point-${id}`,
  known: ago(70),
  held: ["an iPhone"],
  near: false,
  away: null,
  since: null,
  why: "",
  tasks: [],
  ...more,
});
const PLACES = [
  place("home", "Home", 1, "Lisbon, Portugal", {
    near: true,
    tasks: ["Log when I come and go", "Warn me about frost"],
  }),
  place("work", "Work", 0.5, "Porto, Portugal", { held: ["a Mac", "an iPhone"], tasks: ["Log when I come and go"] }),
  place("parents", "My parents’ house by the old lighthouse", 8, "Porto, Portugal", {
    rough: true,
    held: [],
    known: ago(900),
  }),
];

/** An hz that keeps what the page tells it; everything else is not there. */
async function madeUpHz(page, app) {
  const presses = [];
  let places = structuredClone(PLACES);
  const named = () => ({
    on: true,
    places,
    tells: { name: "an iPhone", this: Boolean(app), heard: ago(0.1), since: ago(20) },
    missing: app
      ? "Your iPhone tells it only while the Heinzel app is open there. “Also when the app is closed”, under Settings > Places in that app, changes that"
      : "",
    wished: 4,
    watched: 4,
  });
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    async (route) => {
      const path = new URL(route.request().url()).pathname.replace(/^\/api/, "");
      const body = route.request().postDataJSON();
      if (body) presses.push([path, body]);
      if (path === "/system/place/show") return route.fulfill({ json: WHERE });
      if (path === "/system/place/change-named")
        places = places.map((one) => (one.id === body.place ? { ...one, name: body.name, km: body.km } : one));
      else if (path === "/system/place/forget-named") places = places.filter((one) => one.id !== body.place);
      else if (path === "/system/place/restore-named")
        places = [...places, PLACES.find((one) => one.id === body.place)];
      else if (path !== "/system/place/named") return route.fulfill({ status: 404, json: { detail: "not here" } });
      return route.fulfill({ json: named() });
    },
  );
  return presses;
}

async function walk({ browser, engine, width, mode, app }) {
  const context = await browser.newContext({
    viewport: { width, height: width < 700 ? 844 : 900 },
    timezoneId: "Europe/Lisbon",
    ...(width < 1000 ? { hasTouch: true, isMobile: true } : {}),
  });
  const page = await context.newPage();
  page.setDefaultTimeout(scaled(15_000));
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  const presses = await madeUpHz(page, app);
  await page.goto(`${base}/e2e/places.html?mode=${mode}${app ? "&app=open" : ""}`);
  const press = (name) => {
    const target = page.getByRole("button", { name, exact: true });
    return width < 1000 ? target.tap() : target.click();
  };
  const named = page.getByRole("region", { name: "Places you named" });
  await named.waitFor();
  const sound = async (name) => {
    if (pictures)
      await page.screenshot({
        path: `${pictures}/${name}-${engine}-${width}-${mode}${app ? "-app" : ""}.png`,
        fullPage: true,
      });
    await page.evaluate(axe);
    const violations = await page.evaluate(async () => {
      const found = await window.axe.run(document.body, {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
      });
      return found.violations.map((item) => `${item.id}: ${item.nodes.map((n) => n.target.join(" ")).join("; ")}`);
    });
    assert.deepEqual(violations, [], `axe on ${name}`);
    const wrong = await named.evaluate((region, fingers) => {
      const words = (one) => one.getAttribute("aria-label") ?? one.textContent;
      return {
        wide: [...region.querySelectorAll("*")]
          .filter((one) => one.getBoundingClientRect().right > innerWidth + 0.5)
          .map(words),
        small: [...region.querySelectorAll("button, select, input")]
          .filter((one) => fingers && one.getBoundingClientRect().height < 43.5)
          .map(words),
      };
    }, width < 1000);
    assert.deepEqual(wrong, { wide: [], small: [] }, `${name} fits and can be pressed`);
  };
  const item = (name) => named.getByRole("listitem", { name, exact: true });
  await item("Home").getByText("Lisbon, Portugal · 1 km around it counts as there · set ").waitFor();
  await item("Work").getByText("Its exact middle is on a Mac and an iPhone.").waitFor();
  await sound("places");

  await press("Change Work");
  await named.getByRole("textbox", { name: "Name" }).fill("Office");
  await named.getByRole("combobox").selectOption({ label: "2 km" });
  await sound("change");
  await press("Save");
  await item("Office").getByText("2 km around it counts as there").waitFor();

  await press("Forget Home");
  await item("Home").getByText("Without this place they may miss").waitFor();
  await sound("needed");
  await item("Home").getByRole("button", { name: "Forget", exact: true }).click();
  await named.getByText("“Home” was forgotten.").waitFor();
  assert.equal(await item("Home").count(), 0);
  await sound("forgotten");
  await press("Undo");
  await item("Home").waitFor();
  assert.deepEqual(presses, [
    ["/system/place/change-named", { place: "work", name: "Office", km: 2 }],
    ["/system/place/forget-named", { place: "home", sure: true }],
    ["/system/place/restore-named", { place: "home", name: "Home", km: 1, point: "point-home" }],
  ]);
  if (app) {
    assert.equal(await page.locator("html").getAttribute("data-told"), "app");
    await press("Also when the app is closed");
    await named.getByText("This app tells it also when it is closed.").waitFor();
    await sound("closed");
  } else assert.equal(await page.getByRole("button", { name: "Also when the app is closed" }).count(), 0);
  assert.deepEqual(errors, []);
  await context.close();
}

const server = await journeyServer("places");
await server.listen();
const base = server.resolvedUrls.local[0].replace(/\/$/, "");
const outcomes = [];
try {
  for (const [engine, launcher] of [
    ["chromium", chromium],
    ["webkit", webkit],
  ]) {
    const widths = [390, 1280].filter((width) => !only || only.includes(`${engine}-${width}`));
    if (widths.length === 0) continue;
    const browser = await launcher.launch();
    try {
      for (const width of widths)
        for (const mode of ["light", "dark"]) {
          for (const app of [false, true]) await walk({ browser, engine, width, mode, app });
          outcomes.push({ browser: engine, width, mode });
        }
    } finally {
      await browser.close();
    }
  }
  console.log(JSON.stringify(outcomes));
} finally {
  await server.close();
}
