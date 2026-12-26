// The Updates pane on fixed facts (e2e/update-panel.html), one state per run of the loop: the pane says ONE headline,
// names what the button installs before the click, and never names a release a newer one replaced (bead c6dbr).
// States A, B and C are the three an owner's Mac showed. Nothing is installed; the fixture answers every call.
// Arguments: [directory for screenshots] [file prefix, default "new"] [--shots-only: no assertions, for another tree]
// [--only=A,B,C: just these states] [--tall: a tall phone too] [--theme=FILE].
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const args = process.argv.slice(2).filter((arg) => !arg.startsWith("--"));
const shotsOnly = process.argv.includes("--shots-only");
const [shots, prefix = "new"] = args;
const only = process.argv
  .find((arg) => arg.startsWith("--only="))
  ?.slice(7)
  .split(",");
if (shots) mkdirSync(shots, { recursive: true });

// The Paper theme the app itself ships (serif on paper), so the screenshots show what a person sees: `--theme=FILE`
// takes the answer of `hz system theme list --json` from a file (`uv run hz system theme list --json > FILE`).
// Without it the pane is drawn in the built-in fallback look, and the checks of the look are left out. This script
// starts no other program.
function paperTheme() {
  const file = process.argv.find((arg) => arg.startsWith("--theme="))?.slice(8);
  if (!file) return null;
  const list = JSON.parse(readFileSync(file, "utf8"));
  assert(
    list.themes.some((theme) => theme.name === "paper"),
    `${file} lists no Paper theme`,
  );
  return {
    selected: "paper",
    themes: list.themes.map((theme) => ({ ...theme, selected: theme.name === "paper" })),
  };
}
const themes = paperTheme();

const WAITING = "You have 0.9.92 · 0.9.94 is waiting";
const HOLD = "Automatic updates don't install 0.9.94 yet";
const YOUNG = "It is under 6 hours old; they wait that long. Nothing to do.";
const SKIP = "To skip the wait: installs Heinzelmännchen 0.9.94 and heinzel-sm 0.4.5, then restarts.";
const INSTALLS = "Installs Heinzelmännchen 0.9.94 and heinzel-sm 0.4.5, then restarts.";
const UNREAD = "Couldn't find out what would be installed: GitHub could not be reached. Check for updates tries again.";
const LEFT_OUT = "0.9.95 did not pass its tests, so it is left out.";
const STILL_TESTED = "0.9.95 is still being tested, it can come in about half an hour.";
// Never said: the release a newer one replaced, two states at once, or a claim nobody checked.
const NEVER = ["0.9.93", "up to date", "Updates available", "by hand", "on its way"];

// state, query, headline, button (null: no update button), button enabled, texts the pane shows, texts it must not
// show, and what a click does
const STATES = [
  [
    "A",
    "state=A",
    WAITING,
    "Install 0.9.94 now…",
    true,
    [HOLD, YOUNG, "Last checked 06:55 · Heinzelmännchen and plugins", SKIP, "You confirm first."],
    // 0.9.94 was skipped as too new: nothing is claimed about safety checks the server did not ask for.
    [...NEVER, "safety"],
  ],
  [
    "B",
    "state=B&details=1",
    WAITING,
    "Update",
    false,
    [
      "Installed: 0.9.92",
      "Newest: 0.9.94 · does not install by itself yet",
      "Finding out what would be installed (up to 30 seconds)…",
    ],
    ["0.9.93", "Updates Heinzelmännchen and every plugin", "Reading what would change"],
  ],
  [
    "C",
    "state=C&details=1",
    WAITING,
    "Install 0.9.94 now…",
    true,
    [
      "Heinzelmännchen 0.9.92 → 0.9.94",
      "heinzel-sm 0.4.4 → 0.4.5",
      "6 plugins already newest",
      "3 switch to their official release: heinzel-google, heinzel-example, heinzel-weather. Same version; settings kept.",
    ],
    ["0.9.93", "Installed from git; moves to release", "Updates Heinzelmännchen and every plugin"],
  ],
  [
    "C-newest",
    "state=C&details=1&newest=1",
    WAITING,
    "Install 0.9.94 now…",
    true,
    ["heinzel-clock 0.9.17", "heinzel-hm 0.3.45"],
    ["Installed from git; moves to release"],
  ],
  // The server asked for the verdict of 0.9.94 itself and has none yet: only here are safety checks named.
  [
    "verdict",
    "state=verdict",
    WAITING,
    "Install 0.9.94 now…",
    true,
    [HOLD, "Its safety checks have no result yet. Nothing to do; a newer release may replace it."],
    NEVER,
  ],
  ["unread", "state=unread&details=1", WAITING, null, false, [UNREAD], ["update plan", "so nothing was changed"]],
  [
    "ready",
    "state=ready",
    "0.9.94 and 1 plugin update install at 07:45",
    "Install 0.9.94 now",
    true,
    ["Nothing to do: this happens by itself.", "heinzel-sm 0.4.5 installs by itself", SKIP],
    ["You confirm", "is ready", "safety"],
  ],
  [
    "ready-later",
    "state=ready-later",
    "0.9.94 installs by itself after 09:30",
    "Install 0.9.94 now",
    true,
    ["Nothing to do: this happens by itself."],
    ["You confirm", "Update ready"],
  ],
  // The headline names what installs by itself; the button's line says that a click takes the newer one.
  [
    "ready-newer",
    "state=ready-newer",
    "0.9.93 installs by itself after 09:30",
    "Install 0.9.94 now…",
    true,
    ["0.9.94 is newer; it does not install by itself yet", YOUNG, "Install now gets 0.9.94, not 0.9.93."],
    [],
  ],
  [
    "long",
    "state=long",
    "0.9.94 and 16 plugin updates install at 07:45",
    "Install 0.9.94 now",
    true,
    ["16 plugin updates install by themselves", "Nothing to do: this happens by itself."],
    [],
  ],
  ["current", "state=current", "Everything is up to date · 0.9.92", null, false, [], ["0.9.94", "Nothing to install"]],
  [
    "manual",
    "state=manual",
    "0.9.94 is available · install it here",
    "Update to 0.9.94",
    true,
    ["Automatic updates are off, so nothing installs by itself.", "Plugins are checked when this pane opens", INSTALLS],
    ["aren't being checked", "safety"],
  ],
  [
    "dev",
    "state=dev",
    "0.9.94 installs by itself after 09:30",
    "Install 0.9.94 now",
    true,
    ["Channel: Dev", LEFT_OUT, "Nothing to do: this happens by itself.", SKIP],
    // Only a build of Main waits for a person, and on Dev too nothing untested is offered.
    ["early builds", "You confirm", "Skips its tests", "newest Dev build"],
  ],
  [
    "dev-left-out",
    "state=dev-left-out&details=1",
    "Everything is up to date · 0.9.92",
    null,
    false,
    ["Channel: Dev", LEFT_OUT, "hz 0.9.92 stays: it is the newest release on Dev that passed its tests."],
    ["to 0.9.95", "Install 0.9.95", "Nothing to install"],
  ],
  [
    "dev-no-verdict",
    "state=dev-no-verdict&details=1",
    "Everything is up to date · 0.9.92",
    null,
    false,
    ["Channel: Dev", "hz 0.9.92 stays: hz couldn't ask whether 0.9.95 passed its tests."],
    ["newest release unknown", "Install 0.9.95"],
  ],
  [
    "stable-left-out",
    "state=stable-left-out&details=1",
    "Everything is up to date · 0.9.92",
    null,
    false,
    ["Channel: Stable", STILL_TESTED, "hz 0.9.92 stays: it is the newest release on stable that passed its tests."],
    ["to 0.9.95", "Install 0.9.95", "Nothing to install"],
  ],
  [
    "main",
    "state=main",
    "A newer build is available · install it here",
    "Get the newest main build",
    true,
    [
      "You get early builds: Heinzelmännchen itself waits for you.",
      "Installs the newest main build of Heinzelmännchen and heinzel-sm 0.4.5, then restarts.",
    ],
    ["Heinzelmännchen 0.9.94", "to 0.9.94"],
  ],
  [
    "auto-failed",
    "state=auto-failed",
    "Automatic update to 0.9.94 failed · 06:40",
    "Try 0.9.94 again",
    true,
    [
      "The new version did not start, so the old one was put back.",
      "It tries again by itself after 12:40.",
      "This tries the failed update again now.",
    ],
    ["Nothing to do"],
  ],
  // An owner's Mac: a failure is still recorded, its retry time is over, nothing waits. A past event, no promise.
  [
    "failed-earlier",
    "state=failed-earlier",
    "Everything is up to date · 0.9.92",
    null,
    false,
    [
      "An automatic update failed earlier · Dec 14, 22:00",
      "The new version did not start, so the old one was put back.",
    ],
    ["tries again", "try again", "Automatic update failed ·"],
  ],
  [
    "put-back",
    "state=put-back",
    WAITING,
    "Update to 0.9.94…",
    true,
    [HOLD, "The last automatic update failed and was put back. Install it here, or wait for a newer release."],
    ["Nothing to do", "installs by itself", "To skip the wait"],
  ],
  [
    "blocked",
    "state=blocked",
    "0.9.94 is not installing yet",
    "Update to 0.9.94",
    true,
    ["heinzel-acme 0.2.0 doesn't allow hz 0.9.94, so the update waits."],
    ["Nothing to do", "soon", "09:30", "installs by itself"],
  ],
  [
    "offline",
    "state=offline",
    "Couldn't check for updates right now",
    null,
    false,
    [
      "GitHub could not be reached.",
      "0.9.94 was found earlier",
      "It installs by itself later; no time is known now.",
      "Last good check 02:10 · Heinzelmännchen only",
    ],
    ["09:30", "Nothing to do", "Couldn't find out"],
  ],
  [
    "unknown",
    "state=unknown",
    "Couldn't check for updates right now",
    null,
    false,
    ["GitHub could not be reached.", "It tries again by itself, or use Check for updates."],
    ["Couldn't check plugin updates", "Couldn't find out", "Nothing to install"],
  ],
  [
    "restart",
    "state=restart",
    "0.9.94 is installed · starts after a restart",
    "Load 0.9.94 now",
    true,
    ["This app still runs 0.9.92.", "It restarts by itself once nothing is open or running here."],
    ["Update failed", "fixture has no answer"],
  ],
  [
    "desktop",
    "state=desktop",
    "Desktop app 0.9.90 is older than 0.9.92",
    "Update desktop app",
    true,
    ["It quits, updates and opens again by itself."],
    ["Nothing to install"],
  ],
  ["off", "state=off", "Updates are off here", null, false, ["Update checks are off."], ["Nothing to install"]],
  ["checking", "state=checking", "Checking for updates…", "Update", false, [], ["up to date"]],
  // The click on a release automatic updates hold: nothing installs before the confirmation naming it.
  [
    "A-confirm",
    "state=A",
    WAITING,
    "Install 0.9.94 now…",
    true,
    [],
    [],
    { title: "Install 0.9.94 before automatic updates do?", confirm: "Install 0.9.94 now", says: [YOUNG, INSTALLS] },
  ],
  // The click names 0.9.94, the server has 0.9.95 by then: nothing installs, and the pane names the new target.
  [
    "changed",
    "state=changed",
    "0.9.94 is available · install it here",
    "Update to 0.9.94",
    true,
    [],
    [],
    {
      headline: "Nothing was installed",
      action: "Update to 0.9.95",
      says: ["What would be installed changed. Review it, then update."],
    },
  ],
];
const VIEWPORTS = [
  ["phone", { width: 375, height: 812 }, true],
  ["desktop", { width: 1280, height: 800 }, false],
  // A phone tall enough to show a long pane whole, for comparing screenshots (`--tall`).
  ...(process.argv.includes("--tall") ? [["phone-tall", { width: 375, height: 1640 }, true]] : []),
];

const server = await journeyServer("update-panel");
await server.listen();
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const browser = await chromium.launch();
const seen = [];
try {
  for (const [size, viewport, mobile] of VIEWPORTS) {
    for (const [name, query, headline, action, enabled, shown, hidden, click] of STATES) {
      if (only && !only.includes(name)) continue;
      const page = await browser.newPage({ viewport, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: 2 });
      const errors = [];
      page.on("pageerror", (error) => errors.push(String(error)));
      if (themes) await page.addInitScript((list) => Object.assign(window, { hzFixtureThemes: list }), themes);
      await page.goto(`http://127.0.0.1:${address.port}/e2e/update-panel.html?${query}&open=1`);
      const pane = page.locator("[data-footer-pane]");
      if (shotsOnly) {
        // Another tree may not draw a state at all: say so and go on with the next one.
        const drawn = await pane.waitFor({ timeout: 8000 }).then(
          () => true,
          () => false,
        );
        if (!drawn) {
          console.error(`update-panel: ${name} (${size}) draws no pane in this tree: ${errors[0] ?? "no error"}`);
          await page.close();
          continue;
        }
      }
      await pane.waitFor();
      if (themes) {
        // The real look: the Paper theme's serif and paper, as the app draws them.
        await page.waitForFunction(() => document.documentElement.hasAttribute("data-paper-theme"));
        await page.evaluate(() => document.fonts.ready);
      }
      if (!shotsOnly) {
        await page.getByRole("region", { name: headline, exact: true }).waitFor();
        // The headline is the pane's heading.
        await pane.getByRole("heading", { level: 2, name: headline, exact: true }).waitFor();
        for (const text of shown) await pane.getByText(text).first().waitFor();
        if (action) {
          const button = pane.getByRole("button", { name: action, exact: true });
          await button.waitFor();
          assert.equal(await button.isEnabled(), enabled, `${name}: "${action}" enabled`);
          // The action stays in view however long the pane is, and is never a bare icon: its words say what it does.
          const place = await button.boundingBox();
          assert(
            place && place.y >= 0 && place.y + place.height <= viewport.height,
            `${name} (${size}) action in view`,
          );
          assert.equal(await button.getAttribute("data-pane-action"), "text", `${name} (${size}) action has words`);
        } else {
          // Nothing to install here: no update button stands in the row, only the check.
          // The update button leaves once the plan answered; wait for that, then only the check may stand there.
          await page.waitForFunction(() => {
            const first = document.querySelector("[data-footer-pane] [data-pane-actions] button");
            return (first?.getAttribute("aria-label") ?? first?.textContent) === "Check for updates";
          });
          assert.equal(await pane.locator("[data-pane-actions] button").count(), 1, `${name} (${size}) only the check`);
        }
        const words = (await pane.textContent()) ?? "";
        for (const text of hidden) assert(!words.includes(text), `${name} (${size}) must not say "${text}"`);
        // The pane never grows wider than the screen.
        const box = await pane.boundingBox();
        assert(box && box.x >= 0 && box.x + box.width <= viewport.width, `${name} (${size}) fits the width`);
        const look = await page.evaluate(() => {
          const pane = document.querySelector("[data-footer-pane]");
          const rgb = (value) => (value.match(/[\d.]+/g) ?? []).slice(0, 3).map(Number);
          const light = (value) => {
            const [r, g, b] = rgb(value).map((part) => {
              const unit = part / 255;
              return unit <= 0.03928 ? unit / 12.92 : ((unit + 0.055) / 1.055) ** 2.4;
            });
            return 0.2126 * r + 0.7152 * g + 0.0722 * b;
          };
          const ground = light(getComputedStyle(pane).backgroundColor);
          const ratio = (element) => {
            const ink = light(getComputedStyle(element).color);
            return (Math.max(ink, ground) + 0.05) / (Math.min(ink, ground) + 0.05);
          };
          const quiet = [...pane.querySelectorAll(".text-muted-foreground")].filter((item) => item.textContent.trim());
          const toggle = pane.querySelector('[role="switch"]');
          return {
            font: getComputedStyle(pane).fontFamily,
            paper: getComputedStyle(pane).backgroundImage,
            contrast: Math.min(ratio(pane), ...quiet.map(ratio)),
            small: quiet.filter((item) => Number.parseFloat(getComputedStyle(item).fontSize) < 12).length,
            buttons: [...pane.querySelectorAll("[data-pane-actions] button")].map(
              (button) => button.getBoundingClientRect().height,
            ),
            toggle: toggle ? Number.parseFloat(getComputedStyle(toggle, "::after").height) : null,
            summaries: [...pane.querySelectorAll("summary")]
              .filter((summary) => summary.getClientRects().length)
              .map((summary) => summary.getBoundingClientRect().height),
            live: document.querySelector("[data-update-target]")?.getAttribute("aria-live") ?? null,
            target: Boolean(document.querySelector("[data-update-target]")),
          };
        });
        if (themes) {
          assert.match(look.font, /Source Serif 4/, `${name} (${size}) is set in the Paper theme's serif`);
          assert.match(look.paper, /fibres/, `${name} (${size}) is drawn on paper`);
        }
        // Against the pane's own colour; the paper's fibres are a faint image over it and are not measured.
        assert(look.contrast >= 4.5, `${name} (${size}) text contrast ${look.contrast.toFixed(2)} is at least 4.5`);
        assert.equal(look.small, 0, `${name} (${size}) has no text under 12 px`);
        if (look.target) assert.equal(look.live, "polite", `${name} (${size}) announces what the button installs`);
        if (mobile) {
          for (const height of look.buttons) assert(height >= 44, `${name} (${size}) action is ${height} px high`);
          for (const height of look.summaries) assert(height >= 44, `${name} (${size}) summary is ${height} px high`);
          if (look.toggle !== null)
            assert(look.toggle >= 44, `${name} (${size}) switch takes a ${look.toggle} px touch`);
        }
      } else await page.waitForTimeout(1500);
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      let dialog = false;
      if (click && !shotsOnly) {
        await pane.getByRole("button", { name: action, exact: true }).click();
        const asked = page.getByRole("dialog");
        if (click.confirm) {
          await asked.getByRole("button", { name: click.confirm, exact: true }).waitFor();
          assert.equal(await asked.getAttribute("aria-label").then((label) => label ?? ""), "", "named by its title");
          await page.getByRole("dialog", { name: click.title, exact: true }).waitFor();
          for (const text of click.says) await asked.getByText(text).first().waitFor();
          dialog = true;
        } else {
          // The click was refused: the pane says so and names the new target; nothing was installed.
          await page.getByRole("region", { name: click.headline, exact: true }).waitFor();
          for (const text of click.says) await pane.getByText(text).first().waitFor();
          await pane.getByRole("button", { name: click.action, exact: true }).waitFor();
          const said = (await pane.textContent()) ?? "";
          assert(!said.includes("Update failed"), `${name} (${size}) is no failure`);
          await page.keyboard.press("Escape");
        }
      }
      assert.deepEqual(errors, [], `${name} (${size}) page errors`);
      if (shots) {
        const box = await pane.boundingBox();
        const clip =
          mobile || dialog
            ? undefined
            : {
                x: Math.max(0, box.x - 260),
                y: Math.max(0, box.y - 24),
                width: viewport.width - Math.max(0, box.x - 260),
                height: viewport.height - Math.max(0, box.y - 24),
              };
        await page.screenshot({ path: join(shots, `${prefix}-${name}-${size}.png`), clip });
      }
      seen.push(`${name}/${size}`);
      await page.close();
    }
  }
} finally {
  await browser.close();
  await server.close();
}
console.log(JSON.stringify({ ok: true, states: seen.length, shotsOnly }));
