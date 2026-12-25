// "Suggest a change" (ADR 0141) from the first press to the notice, in a real hz with a made-up tracker plugin:
//   node e2e/point.mjs URL SHOTS send|done ENGINE desktop|phone dark|light
// `send` points into an open dialog and at the health card, draws, writes and sends; the driver reads the issues from
// the tracker's own files.
// `done` runs after the tracker closed that issue and the background job looked: the notice, and the list it opens.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { openAppWithSetupClosed } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const [address, shots, phase, engine, size, scheme] = process.argv.slice(2);
const tracker = process.env.ACME_TRACKER_DIR;
const phone = size === "phone";
const axe = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");
mkdirSync(shots, { recursive: true });
const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
const problems = [];

try {
  const context = await browser.newContext({
    serviceWorkers: "block",
    viewport: phone ? { width: 390, height: 844 } : { width: 1440, height: 900 },
    colorScheme: scheme,
    deviceScaleFactor: 2,
    hasTouch: phone,
    ...(phone && { isMobile: true }),
  });
  const page = await context.newPage();
  page.setDefaultTimeout(scaled(20_000));
  page.on("pageerror", (error) => problems.push(String(error)));
  await page.addInitScript((theme) => localStorage.setItem("hz.theme", theme), scheme);
  const shot = (name) => page.screenshot({ path: join(shots, `${name}-${engine}-${size}-${scheme}.png`) });
  const accessible = async (scope) => {
    await page.evaluate(axe);
    const found = await page.evaluate(
      (selector) => window.axe.run(selector, { runOnly: ["wcag2a", "wcag2aa", "wcag21aa"] }),
      scope,
    );
    assert.deepEqual(
      found.violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html.slice(0, 160))]),
      [],
      `${scope} in ${engine} ${size} ${scheme}`,
    );
  };
  const url = new URL(address);
  if (phase === "done") {
    await openAppWithSetupClosed(page, url);
    await done({ page, shot, accessible });
  } else {
    // hz says whether it can be offered only after the shortcut was pressed: such an early press counts too.
    let pressed;
    const early = new Promise((resolve) => {
      pressed = resolve;
    });
    const held = async (route) => {
      await early;
      await route.continue();
    };
    await page.route("**/api/suggest/ready", held, { times: 1 });
    await openAppWithSetupClosed(page, url);
    await send({ page, shot, accessible, pressed });
  }
  assert.deepEqual(problems, []);
  console.log(JSON.stringify({ phase, engine, size, scheme, ok: true }));
} finally {
  await browser.close();
}

async function send({ page, shot, accessible, pressed }) {
  const bar = page.getByRole("dialog", { name: "Pick what should be different" });
  const frame = page.locator("[data-point-frame]");
  const said = bar.getByRole("status");
  const card = page
    .getByRole("listitem")
    .filter({ has: page.locator('a[href="/doctor"]') })
    .first();
  await card.waitFor();
  // What the doctor found on this machine; a longer title is cut off where the card is named.
  const cardStart = (await card.getByRole("heading").textContent()).slice(0, 50);
  // A field with a secret, where the picture will be: it must be black in it from the start.
  await card.evaluate((element) => {
    const field = document.createElement("input");
    field.type = "password";
    field.value = "correct horse battery";
    field.setAttribute("aria-label", "Password");
    field.dataset.testid = "secret";
    field.style.cssText = "width:200px;height:28px;background:#fff;color:#000";
    element.append(field);
  });
  const middle = async (target) => {
    const box = await target.boundingBox();
    return [box.x + box.width / 2, box.y + box.height / 2];
  };
  const point = async (target) => {
    const [x, y] = await middle(target);
    if (phone) await page.touchscreen.tap(x, y);
    else await page.mouse.move(x, y);
  };
  /** The frame has stopped moving. */
  const still = () =>
    frame.evaluate((element) => Promise.all(element.getAnimations().map((animation) => animation.finished)));
  const sheet = page.getByRole("dialog", { name: "Suggest a change" });
  const canvas = sheet.getByRole("img", { name: /^Picture of / });
  const field = sheet.getByRole("textbox", { name: "What should be different?" });
  const sent = page.locator('[data-point="sent"]');

  // Over a modal dialog, which makes everything outside itself dead: the sheet and the notice work above it, and
  // closing them leads back into it with what was typed there.
  const search = page.getByRole("dialog").getByRole("combobox");
  await page.keyboard.press("Control+k");
  await search.fill("doctor");
  await page.keyboard.press("Control+Shift+U");
  pressed();
  await bar.waitFor();
  await point(search);
  await said.filter({ hasText: /Search/ }).waitFor({ state: "attached" });
  await still();
  await shot("0-pick-in-a-dialog");
  if (phone) await bar.getByRole("button", { name: "This one" }).tap();
  else await page.mouse.click(...(await middle(search)));
  await canvas.waitFor();
  await field.click();
  await field.fill("Show the day beside every hit.");
  await shot("0-write-over-a-dialog");
  await page.keyboard.press("Escape");
  await sheet.waitFor({ state: "detached" });
  assert.equal(await search.inputValue(), "doctor");
  await page.keyboard.press("Control+Shift+U");
  assert.equal(await field.inputValue(), "Show the day beside every hit.");
  await sheet.getByRole("button", { name: "Send" }).click();
  await sent.getByRole("link", { name: "Open it" }).waitFor();
  await sheet.waitFor({ state: "detached" });
  await shot("0-sent-over-a-dialog");
  await sent.getByRole("button", { name: "Close" }).click();
  await sent.waitFor({ state: "detached" });
  assert.equal(await search.inputValue(), "doctor");
  await page.keyboard.press("Escape");
  await search.waitFor({ state: "hidden" });

  // The ways in: the key, the account menu, the search. Escape ends it each time.
  await page.keyboard.press("Control+Shift+U");
  await bar.waitFor();
  for (const key of ["Space", "Tab", "Tab", "Shift+Tab"]) await page.keyboard.press(key);
  const inBar = () => document.activeElement.closest("[data-point-bar]") !== null;
  assert.ok(await page.evaluate(inBar), "Tab stays in the bar");
  await page.keyboard.press("Escape");
  await bar.waitFor({ state: "detached" });
  await page.keyboard.press("Control+k");
  await search.fill("suggest a change");
  await page.keyboard.press("Enter");
  await bar.waitFor();

  // Pointing marks and never presses.
  const open = card
    .getByRole("link", { name: "Open" })
    .or(card.getByRole("button", { name: "Open" }))
    .first();
  const before = page.url();
  await point(open);
  await said.filter({ hasText: /^Open \(in / }).waitFor({ state: "attached" });
  assert.equal(page.url(), before);
  // The keys go to what stands beside it, and back.
  await page.keyboard.press("ArrowLeft");
  await said.filter({ hasNotText: /^Open \(in / }).waitFor({ state: "attached" });
  await page.keyboard.press("ArrowRight");
  await said.filter({ hasText: /^Open \(in / }).waitFor({ state: "attached" });
  if (phone) {
    await bar.getByRole("button", { name: "A bigger part" }).tap();
    for (const name of ["A bigger part", "A smaller part", "This one", "End"]) {
      const box = await bar.getByRole("button", { name }).boundingBox();
      assert.ok(box.width >= 44 && box.height >= 44, `${name} is ${box.width} x ${box.height}`);
    }
  } else await page.keyboard.press("ArrowUp");
  await said.filter({ hasText: cardStart, hasNotText: /^Open \(in / }).waitFor({ state: "attached" });
  // The frame lies around the card itself.
  await still();
  const [marked, whole] = [await frame.boundingBox(), await card.boundingBox()];
  for (const edge of ["x", "y"]) assert.ok(Math.abs(marked[edge] + 2 - whole[edge]) < 2, `${edge} of the frame`);
  assert.ok(Math.abs(marked.width - 4 - whole.width) < 2, `the frame is ${marked.width}, the card ${whole.width}`);
  const strip = await bar.boundingBox();
  const footer = await page.locator("footer.workspace-footer, [data-footer-width]").first().boundingBox();
  if (!phone && footer) assert.ok(strip.y + strip.height <= footer.y, "the bar stands above the footer");
  assert.ok(strip.x >= 0 && strip.x + strip.width <= page.viewportSize().width);
  await accessible('[data-point="picker"]');
  await shot("1-pick");
  if (phone) await bar.getByRole("button", { name: "This one" }).tap();
  else await page.keyboard.press("Enter");

  // The sheet: the picture is there, what is secret in it is black, and the field has the focus.
  await canvas.waitFor();
  assert.ok(await field.evaluate((element) => element === document.activeElement));
  const secret = await page.getByTestId("secret").boundingBox();
  const colours = await canvas.evaluate(
    async (element, at) => {
      // The picture begins 28 px outside the card, or at the window's edge.
      await new Promise((resolve) => setTimeout(resolve, 200));
      const scale = element.width / element.clientWidth;
      const context = element.getContext("2d");
      const real = element.width / at.width;
      const x = (at.secret.x - at.left) * real;
      const y = (at.secret.y - at.top) * real;
      const seen = context.getImageData(x + 4, y + 4, (at.secret.width - 8) * real, (at.secret.height - 8) * real).data;
      const all = context.getImageData(0, 0, element.width, element.height).data;
      const tones = new Set();
      for (let index = 0; index < all.length; index += 4 * 97)
        tones.add(`${all[index]},${all[index + 1]},${all[index + 2]}`);
      // The frame stands 3 px outside the card, in the colour of the picker's own.
      const probe = document.createElement("canvas").getContext("2d");
      probe.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--color-primary");
      probe.fillRect(0, 0, 1, 1);
      const [wanted] = [probe.getImageData(0, 0, 1, 1).data];
      const line = context.getImageData(
        (at.box.x - 3 - at.left) * real,
        (at.box.y + at.box.height / 2 - at.top) * real,
        1,
        1,
      ).data;
      const framed = [0, 1, 2].every((tone) => Math.abs(line[tone] - wanted[tone]) < 24);
      return { framed, scale, lightest: Math.max(...seen.filter((_, index) => index % 4 !== 3)), tones: tones.size };
    },
    cropOf(whole, secret, page.viewportSize()),
  );
  assert.equal(colours.lightest, 0, "the password field is black in the picture");
  assert.ok(colours.framed, "the picture frames what was chosen");
  assert.ok(colours.tones > 8, `the picture shows the page (${colours.tones} tones)`);

  // A pen, a brush that blacks out, undo.
  const stroke = async (...spots) => {
    const box = await canvas.boundingBox();
    const at = ([x, y]) => [box.x + box.width * x, box.y + box.height * y];
    await page.mouse.move(...at(spots[0]));
    await page.mouse.down();
    for (const spot of spots.slice(1)) await page.mouse.move(...at(spot), { steps: 5 });
    await page.mouse.up();
  };
  const undo = sheet.getByRole("button", { name: "Undo" });
  assert.ok(await undo.isDisabled());
  await stroke([0.1, 0.5], [0.3, 0.7]);
  await undo.click();
  assert.ok(await undo.isDisabled());
  await stroke([0.08, 0.32], [0.2, 0.22], [0.36, 0.3], [0.3, 0.46], [0.1, 0.46], [0.08, 0.32]);
  await sheet.getByRole("radio", { name: "Black out" }).click();
  const under = { x: 0.56, y: 0.3 }; // the brush
  const shown = await canvas.evaluate((element, at) => {
    const spot = [element.width * at.x, element.height * at.y].map(Math.round);
    return { spot, width: element.width, colour: [...element.getContext("2d").getImageData(...spot, 1, 1).data] };
  }, under);
  assert.notDeepEqual(shown.colour, [0, 0, 0, 255], "not black before the brush");
  await stroke([0.5, 0.3], [0.62, 0.3]);

  const words = "Say here what is wrong, not only how much. I always have to open it.";
  const send = sheet.getByRole("button", { name: "Send" });
  assert.ok(await send.isDisabled());
  await field.fill(words);
  await accessible('[data-point="sheet"]');
  await shot("2-write");
  // In sight without opening anything: what goes along in short.
  await sheet.getByText(`Goes along: Today, the card “${cardStart}`).click();
  for (const fact of ["Title", "Page", "Part", "Version", "Window", "Look", "Picture"])
    assert.ok(await sheet.getByRole("term").filter({ hasText: fact }).isVisible(), fact);
  // Unfolded, the list is in sight by itself: below the edge nobody knew that there was more (bead muiwe).
  await page.waitForFunction(() => {
    const list = document.querySelector('[data-point="sheet"] details dl');
    const box = list?.parentElement?.parentElement?.getBoundingClientRect();
    const { top, bottom } = list?.getBoundingClientRect() ?? {};
    return box && top >= box.top && bottom <= box.bottom + 1;
  });
  await shot("3-what-goes-along");

  // Closed by accident, or the page loaded again: what was written is still there.
  await page.keyboard.press("Escape");
  await sheet.waitFor({ state: "detached" });
  await page.keyboard.press("Control+Shift+U");
  assert.equal(await field.inputValue(), words);
  await canvas.waitFor();

  // An error keeps everything typed.
  writeFileSync(join(tracker, "refuse-issues"), "");
  await send.click();
  await sheet.getByRole("alert").waitFor();
  assert.equal(await field.inputValue(), words);
  await sheet.getByRole("alert").scrollIntoViewIfNeeded();
  await shot("4-error");
  rmSync(join(tracker, "refuse-issues"));

  await send.click();
  await sent
    .getByRole("status")
    .filter({ hasText: /^Sent\. / })
    .waitFor();
  assert.match(
    await sent.getByRole("link", { name: "Open it" }).getAttribute("href"),
    /^https:\/\/acme\.invalid\/ACME-\d+$/,
  );
  await sheet.waitFor({ state: "detached" });
  // What was blacked out is gone from the bytes the tracker got, not only covered on the screen.
  const key = /ACME-\d+/.exec(await sent.getByRole("link", { name: "Open it" }).getAttribute("href"))[0];
  const got = await page.evaluate(
    async ({ bytes, spot }) => {
      const file = new Blob([Uint8Array.from(atob(bytes), (letter) => letter.charCodeAt(0))]);
      const picture = await createImageBitmap(file);
      const copy = new OffscreenCanvas(picture.width, picture.height).getContext("2d");
      copy.drawImage(picture, 0, 0);
      return { width: picture.width, colour: [...copy.getImageData(...spot, 1, 1).data] };
    },
    { bytes: readFileSync(join(tracker, "files", key, "picture.png")).toString("base64"), spot: shown.spot },
  );
  assert.deepEqual(got, { width: shown.width, colour: [0, 0, 0, 255] }, "black under the brush in the sent picture");
  const room = await sent.boundingBox();
  for (const action of await sent.locator("a, button").all()) {
    const box = await action.boundingBox();
    assert.ok(box.x >= room.x && box.x + box.width <= room.x + room.width, "every action stands inside the notice");
  }
  await accessible('[data-point="sent"]');
  await shot("5-sent");
  await sent.getByRole("link", { name: "Your suggestions" }).click();
  const list = page.getByRole("dialog", { name: "Your suggestions" });
  await list
    .getByRole("listitem")
    .filter({ hasText: "Say here what is wrong" })
    .first()
    .getByText("Not started yet", { exact: true })
    .waitFor();
  await page.keyboard.press("Escape");
  await list.waitFor({ state: "detached" });
}

/** Where the picture lies in the window: the card with 28 px around it, at least 360 x 200 (features/point/picture.ts). */
function cropOf(box, secret, view) {
  const span = (from, to, least, all) => {
    let start = Math.max(0, from - 28);
    let end = Math.min(all, to + 28);
    const missing = Math.min(least, all) - (end - start);
    if (missing > 0) {
      start = Math.max(0, start - missing / 2);
      end = Math.min(all, start + Math.min(least, all));
      start = Math.max(0, end - Math.min(least, all));
    }
    return [Math.floor(start), Math.ceil(end)];
  };
  const [left, right] = span(box.x, box.x + box.width, 360, view.width);
  const [top] = span(box.y, box.y + box.height, 200, view.height);
  return { left, top, width: right - left, box, secret };
}

async function done({ page, shot, accessible }) {
  // The notice stands in the list of notifications; a press on it leads to the suggestions.
  await page.goto(new URL("/?panel=notifications", page.url()).href);
  const notice = page
    .getByRole("region", { name: "Notifications", exact: true })
    .getByRole("button", { name: /Done: Say here what is wrong.*The card names each check\./s })
    .first();
  await notice.waitFor();
  await page.locator("#splash").waitFor({ state: "hidden" });
  await shot("6-notice");
  await notice.click();
  const list = page.getByRole("dialog", { name: "Your suggestions" });
  await list
    .getByRole("listitem")
    .filter({ hasText: /The card names each check\.Done/ })
    .first()
    .waitFor();
  await accessible('dialog[open][aria-modal="true"]');
  await shot("7-list");
  // From the list one can go on at once.
  for (let turn = 0; turn < 12; turn += 1) {
    await list.getByRole("button", { name: "Suggest a change" }).click();
    try {
      await page.getByRole("dialog", { name: "Pick what should be different" }).waitFor({ timeout: 4000 });
    } catch {
      const state = await page.evaluate(() => ({
        url: location.href.replace(/token=[^&]*/, ""),
        points: [...document.querySelectorAll("[data-point],[data-point-bar]")].map((e) => [
          e.dataset.point ?? "bar",
          e.isConnected,
          e.matches(":popover-open"),
          e.parentElement?.tagName,
          JSON.stringify(e.getBoundingClientRect()),
          getComputedStyle(e).display,
        ]),
        dialogs: [...document.querySelectorAll("dialog")].map((d) => [
          d.getAttribute("aria-labelledby"),
          d.open,
          d.matches(":modal"),
        ]),
        text: document.body.innerText.slice(0, 300),
      }));
      console.error("MISSING turn", turn, JSON.stringify(state), "PROBLEMS", JSON.stringify(problems));
      process.exitCode = 3;
      return;
    }
    await page.keyboard.press("Escape");
    await page.getByRole("dialog", { name: "Pick what should be different" }).waitFor({ state: "detached" });
    await page.goto(new URL("/?panel=suggestions", page.url()).href);
    await page.locator("#splash").waitFor({ state: "hidden" });
    await list.getByRole("button", { name: "Suggest a change" }).waitFor();
  }
}
