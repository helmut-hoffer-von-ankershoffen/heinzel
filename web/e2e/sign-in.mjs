import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { chromium } from "playwright-core";
import { openAppWithSetupClosed } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

// A calendar whose sign-in ended, on a phone, a tablet and the computer hz runs on: one press on the card signs in
// again, the page opens on that computer, and the day is there without another press. The first time, when nobody knows
// what was allowed before, the card asks; the next time it says what it will ask for. Argv: the app's address, a
// folder for pictures and, for a run with a real connector, a module whose default export plays the person at the
// vendor's page (`expire(first)` and `allow()`); without it the answers are made up here.
const [address, shots, person] = process.argv.slice(2);
const url = new URL(address);
const real = person ? (await import(person)).default : null;
await mkdir(shots, { recursive: true });

const COMPUTER = "Kitchen Mac";
const TITLE = real ? "Google" : "Example Calendar";
const NAME = real ? "google" : "fictional";
const ACCOUNT = "mira@example.com";
const THINGS = real ? "files and calendar" : "calendar";
const ASKED = real ? "Files and calendar, read and change" : "Calendar, read and change";
const PROBLEM = `${NAME} is not signed in, or its sign-in expired (invalid_grant). Sign in again: hz setup ${NAME}.`;
const PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 Version/26.0 Mobile/15E148";
const TABLET = "Mozilla/5.0 (iPad; CPU OS 26_0 like Mac OS X) AppleWebKit/605.1.15 Version/26.0 Mobile/15E148";
const DEVICES = [
  { width: 390, height: 844, userAgent: PHONE, hasTouch: true, here: false },
  { width: 820, height: 1180, userAgent: TABLET, hasTouch: true, here: false },
  { width: 1280, height: 800, here: true },
];

const grant = (id, capability, mode, needed) => ({
  grant: {
    id,
    title: `${mode === "read" ? "Read" : "Change"} your ${capability}`,
    explanation: `Heinzel can ${mode === "read" ? "see" : "change"} your ${capability}.`,
    capability,
    modes: [mode],
    scopes: [],
    default: needed,
  },
  state: "unknown",
  needed,
});

/** The connector as the server would tell it: what the page sent, and where its one sign-in stands. */
async function madeUp(page) {
  const world = { signedIn: false, flow: null, attempts: 0, sent: [], allowed: null };
  const answer = (path, body) =>
    page.route(
      (candidate) => candidate.pathname === path,
      async (route) => {
        if (route.request().method() === "POST") world.sent.push([path, route.request().postDataJSON()]);
        await route.fulfill({ json: await body(route) });
      },
    );
  const connector = {
    name: NAME,
    title: TITLE,
    sign_in: true,
    capabilities: [{ capability: "calendar", used: true }],
    login: { signed_in: false, command: `hz setup ${NAME}` },
  };
  const day = { timezone: "UTC", first: null, asked: 0, overlap: null, unread: null, soon: false };
  await answer("/api/org/meetings", () => ({ ...day, problem: world.signedIn ? null : PROBLEM }));
  await answer("/api/system/connector/list", () => ({ connectors: [connector] }));
  await answer("/api/system/connector/access", () => ({
    name: NAME,
    title: TITLE,
    computer: COMPUTER,
    flow: world.flow,
    asks: world.allowed ?? ["calendar-read"],
    remembered: world.allowed !== null,
    status: {
      signed_in: world.signedIn,
      account: "",
      grants: [
        grant("calendar-read", "calendar", "read", true),
        grant("mail-read", "mail", "read", false),
        grant("calendar-write", "calendar", "write", false),
      ],
      tool: "ready",
      install: "",
      problem: "",
      live: false,
    },
    message: "",
  }));
  await answer("/api/system/connector/connect", () => {
    world.attempts += 1;
    world.flow = {
      id: `attempt-${world.attempts}`,
      connector: NAME,
      state: "waiting",
      message: "",
      opened: true,
      progress: { url: "https://example.invalid/consent", code: "", finish_on: "host", message: "" },
    };
    return world.flow;
  });
  await answer("/api/system/connector/flow", () => world.flow);
  await answer("/api/system/connector/cancel", () => {
    world.flow = { ...world.flow, state: "cancelled", message: "Cancelled. Nothing changed." };
    return world.flow;
  });
  world.expire = (first) => {
    if (first) world.allowed = null;
    world.signedIn = false;
    world.flow = null;
  };
  world.allow = () => {
    world.signedIn = true;
    world.allowed = world.sent.findLast(([path]) => path.endsWith("/connect"))[1].allow;
    world.flow = { ...world.flow, state: "succeeded", message: `Signed in to ${TITLE}.`, account: ACCOUNT };
  };
  return world;
}

const browser = await chromium.launch({ headless: true });
try {
  for (const { width, height, here, ...device } of DEVICES) {
    const context = await browser.newContext({ viewport: { width, height }, serviceWorkers: "block", ...device });
    const page = await context.newPage();
    const shot = (name) => page.screenshot({ path: join(shots, `${width}-${name}.png`) });
    const fits = async (name) => {
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert.ok(wide <= 0, `${width} ${name}: the page is ${wide} px too wide`);
    };
    const world = real ?? (await madeUp(page));
    if (real) {
      // The name of the computer this runs on has no place in a picture.
      await page.route("**/api/system/connector/access*", async (route) => {
        try {
          const response = await route.fetch();
          await route.fulfill({ response, json: { ...(await response.json()), computer: COMPUTER } });
        } catch (error) {
          if (!page.isClosed()) throw error; // the page went away while hz was answering
        }
      });
    }
    const card = page.locator('[data-widget="meeting-tile"]');
    const ended = card.getByText(`${TITLE} asks you to sign in again.`);
    const button = (name) => card.getByRole("button", { name, exact: true });
    // The words come with the connector's answer, and only then can a button be pressed.
    const pressable = async (name) => {
      const found = card.locator("button:not([disabled])").and(button(name));
      await found.waitFor({ timeout: scaled(60000) });
      const box = await found.boundingBox();
      assert.ok(box.height >= 44, `${width}: ${name} is ${box.height} px high`);
      return found;
    };

    await world.expire(true);
    await openAppWithSetupClosed(page, url);
    await ended.waitFor({ timeout: scaled(60000) });
    const change = await pressable(`Read and change: sign in to ${TITLE}`);
    await pressable(`Read only: sign in to ${TITLE}`);
    await card.getByText("Read only, or read and change?").waitFor();
    await card.getByText(`For ${THINGS}. Heinzel still asks you before each change. Not asked for: mail.`).waitFor();
    const there = card.getByText(`${TITLE}’s page opens on “${COMPUTER}”. You finish there.`);
    if (!here) await there.waitFor();
    assert.equal(await there.count(), here ? 0 : 1);
    await fits("before");
    await shot("1-before");

    // Each permission can be chosen in place too.
    await (await pressable(`Choose each: what ${TITLE} is asked for`)).click();
    await card.getByRole("checkbox", { name: /Read your mail/ }).check();
    await card.getByText(/mail, read only ·/).waitFor();
    await fits("each");
    await shot("1-each");
    await button(`Change what ${TITLE} is asked for`).click();

    await change.click();
    const waiting = here
      ? `${TITLE}’s page is open in your browser.`
      : `Go to “${COMPUTER}”: ${TITLE}’s page is open there.`;
    await card.getByText(waiting).waitFor({ timeout: scaled(30000) });
    await fits("waiting");
    await shot("2-waiting");

    // Cancel leads back to the question, and a second attempt starts from there.
    await button("Cancel").click();
    await card.getByText(/^(Cancelled|The sign-in was cancelled)/).waitFor({ timeout: scaled(30000) });
    await change.click();
    await card.getByText(waiting).waitFor({ timeout: scaled(30000) });

    await world.allow();
    await page
      .getByText(`Signed in to ${TITLE} as ${ACCOUNT}. It is read again now.`)
      .first()
      .waitFor({ timeout: scaled(30000) });
    await ended.waitFor({ state: "detached", timeout: scaled(30000) });
    assert.equal(await page.getByRole("button", { name: /sign in to/i }).count(), 0);
    await fits("after");
    await shot("3-after");
    if (world.sent) {
      const asked = world.sent.filter(([path]) => path.startsWith("/api/system/connector/"));
      const allow = ["calendar-read", "calendar-write"];
      const start = ["/api/system/connector/connect", { name: NAME, allow, wait: false, show: true }];
      assert.deepEqual(asked, [start, ["/api/system/connector/cancel", { flow: "attempt-1" }], start]);
    }

    // The next time it ends, the card knows: one line, one button.
    await world.expire(false);
    await page.goto("about:blank"); // the same address again would not load it anew
    await openAppWithSetupClosed(page, url);
    await ended.waitFor({ timeout: scaled(60000) });
    await pressable(`Sign in to ${TITLE}`);
    await card.getByText(`${ASKED} ·`).waitFor();
    await pressable(`Change what ${TITLE} is asked for`);
    assert.equal(await card.getByText("Read only, or read and change?").count(), 0);
    await fits("next time");
    await shot("4-next-time");
    await context.close();
  }
} finally {
  await browser.close();
}
