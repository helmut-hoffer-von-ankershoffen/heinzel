// The look editor on the page of a Heinzel that shows a mood, against a real hz: at least one value of every part, quick
// presses, and "Surprise me", on a desk and on a phone. Each is saved, and seen on the page, in the chat's head and after
// a reload. A made-up hz takes any body: with one, no press counted for days and no walk saw it.
// Without a Heinzel yet, the first start: its figure changes under a scrolled page on a phone.
// argv: the app's URL, the Heinzel's id or "-" for the first start, the engine. HZ_LOOK_PICTURES: a folder for pictures.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium, webkit } from "playwright-core";
import { appTakesInput, openAppWithSetupClosed, toChat, toPage } from "./chat-ready.mjs";
import { pageRests } from "./page-rests.mjs";
import { scaled } from "./timing.mjs";

const [, , address, session, engine] = process.argv;
const url = new URL(address);
const token = /(?:^#|&)token=([^&]+)/.exec(url.hash)?.[1] ?? "";
const pictures = process.env.HZ_LOOK_PICTURES;
if (pictures) mkdirSync(pictures, { recursive: true });
url.pathname = `/heinzel/${session}`;

/** What hz has saved: the words of the record, as the drawing names them. */
const DRAWN = {
  age: "age",
  build: "build",
  beard: "beard",
  hat: "hat",
  hat_kind: "hat-kind",
  hair: "hair",
  hair_style: "hair-style",
  shirt: "shirt",
  pattern: "pattern",
  trousers: "trousers",
  boots: "boots",
};
const inOrder = (accessories) => [...(accessories ?? [])].sort().join(" ");
async function asked(path, body) {
  const headers = { Authorization: `Bearer ${decodeURIComponent(token)}`, "Content-Type": "application/json" };
  const sent = body ? { method: "POST", body: JSON.stringify({ session_id: session, ...body }) } : {};
  const answer = await fetch(new URL(path, url.origin), { headers, ...sent });
  assert.equal(answer.status, 200, path);
  const { appearance, profile_revision } = await answer.json();
  return { appearance, revision: profile_revision };
}
const saved = () => asked(`/api/heinzel/session?session_id=${session}`);
/** As it was born, before anybody opens its page: what is pressed is always something new. */
async function plain(age = "grown") {
  const { revision } = await saved();
  const appearance = { age, build: "regular" };
  await asked("/api/heinzel/profile", { request_id: crypto.randomUUID(), expected_revision: revision, appearance });
}

/** The part, the value that is pressed there, and what hz has then. */
const EVERY = [
  ["Hat", "Teal", { hat: "teal" }],
  ["Hat", "Straw hat", { hat_kind: "straw" }],
  ["Hair", "Curls", { hair_style: "curls" }],
  ["Hair", "Blond", { hair: "blond" }],
  ["Beard", "Medium", { beard: "medium" }],
  ["Shirt", "Rose", { shirt: "rose" }],
  ["Shirt", "Dots", { pattern: "dots" }],
  ["Trousers", "Black", { trousers: "black" }],
  ["Boots", "Red", { boots: "red" }],
  ["Figure", "Round", { build: "round" }],
  ["Age", "Old", { age: "old" }],
  ["Extras", "Scarf", { accessories: ["scarf"] }],
];

async function walk(browser, width) {
  const phone = width < 700;
  const context = await browser.newContext({
    serviceWorkers: "block",
    viewport: { width, height: phone ? 844 : 900 },
    ...(phone ? { hasTouch: true, isMobile: true } : {}),
  });
  const page = await context.newPage();
  page.setDefaultTimeout(scaled(15_000));
  const refused = [];
  page.on("response", async (response) => {
    if (new URL(response.url()).pathname === "/api/heinzel/profile" && response.status() !== 200)
      refused.push(`${response.status()} ${await response.text().catch(() => "")}`);
  });
  const press = (target) => (phone ? target.tap() : target.click());
  const picture = async (what) => {
    if (pictures) await page.screenshot({ path: `${pictures}/${what}-${engine}-${width}.png` });
  };
  const header = page.locator("main header");
  const figure = header.locator('svg[data-view="full"]').first();
  const head = page
    .getByRole("complementary", { name: "Chat" })
    .getByRole("button", { name: /\. Switch Heinzel$/ })
    .locator('svg[data-view="bust"]');
  /** The drawing shows exactly the look that hz has. */
  const shows = async (drawing, { appearance }, where) => {
    const wanted = Object.entries(DRAWN).map(([field, data]) => [data, appearance[field] ?? null]);
    const now = () =>
      drawing.evaluate(
        (svg, fields) => [
          ...fields.map((field) => [field, svg.getAttribute(`data-${field}`)]),
          ["accessories", svg.getAttribute("data-accessories")],
        ],
        Object.values(DRAWN),
      );
    const until = Date.now() + scaled(10_000);
    let seen;
    do {
      seen = await now();
      const extras = seen.at(-1);
      extras[1] = inOrder(extras[1]?.split(" "));
      if (JSON.stringify(seen) === JSON.stringify([...wanted, ["accessories", inOrder(appearance.accessories)]]))
        return;
      await page.waitForTimeout(50);
    } while (Date.now() < until);
    assert.deepEqual(seen, [...wanted, ["accessories", inOrder(appearance.accessories)]], where);
  };
  const editor = page.getByRole("region", { name: "Change the look" });
  const open = async () => {
    await press(header.getByRole("button", { name: "Change the look" }));
    await editor.waitFor();
  };
  /** hz has the look after `count` more changes; the page says so, and the chat's head shows it as well. */
  const counts = async (before, count, what, words = "Saved") => {
    const until = Date.now() + scaled(10_000);
    let now = await saved();
    while (now.revision < before.revision + count && Date.now() < until) {
      await page.waitForTimeout(50);
      now = await saved();
    }
    assert.deepEqual(refused, [], what);
    assert.equal(now.revision, before.revision + count, `hz has saved ${what}`);
    await header.getByText(words, { exact: true }).waitFor();
    assert.equal(await header.getByRole("alert").count(), 0, `nothing is said against ${what}`);
    await shows(figure, now, `the page after ${what}`);
    if (!phone) await shows(head, now, `the chat's head after ${what}`);
    return now;
  };
  const choose = async (part, ...values) => {
    await press(
      editor.getByRole("radiogroup", { name: "What to change" }).getByRole("radio", { name: part, exact: true }),
    );
    for (const value of values)
      await press(editor.getByRole(part === "Extras" ? "checkbox" : "radio", { name: value, exact: true }));
  };
  /** Undo stays under the finger: three presses on the spot where it stood first take back three looks. */
  const backThrice = async (before, what) => {
    const undo = header.getByRole("button", { name: "Undo", exact: true });
    await undo.scrollIntoViewIfNeeded();
    const box = await undo.boundingBox();
    const spot = [box.x + box.width / 2, box.y + box.height / 2];
    await picture(`undo-before-${what.replaceAll(" ", "-")}`);
    for (let count = 0; count < 3; count += 1) {
      await (phone ? page.touchscreen.tap(...spot) : page.mouse.click(...spot));
      await page.waitForTimeout(300);
    }
    const now = await counts(before, 3, `three presses on the spot of Undo after ${what}`, "Back as it was");
    await picture(`undo-after-${what.replaceAll(" ", "-")}`);
    return now;
  };
  /** The page anew with a Heinzel of this age, the editor open. */
  const anew = async (age) => {
    await plain(age);
    await page.reload();
    await appTakesInput(page);
    await toPage(page);
    await pageRests(page);
    await open();
    return saved();
  };
  try {
    await plain();
    await openAppWithSetupClosed(page, url);
    await toPage(page);
    await pageRests(page);
    assert.ok(await figure.getAttribute("data-mood"), "it shows a mood");
    await open();
    let now = await saved();
    for (const [part, value, look] of EVERY) {
      await press(
        editor.getByRole("radiogroup", { name: "What to change" }).getByRole("radio", { name: part, exact: true }),
      );
      const values = editor.getByRole(part === "Extras" ? "checkbox" : "radio", { name: value, exact: true });
      await press(values.last());
      now = await counts(now, 1, `${part}: ${value}`);
      for (const [field, one] of Object.entries(look))
        assert.deepEqual(now.appearance[field], one, `${part}: ${value}`);
    }
    await picture("every-part");
    // Quick presses, none of which waits for the one before: each counts, and the last one stays.
    await choose("Hat");
    const quick = ["Rust", "Blue", "Green", "Purple"];
    for (const hat of quick) await press(editor.getByRole("radio", { name: hat, exact: true }));
    now = await counts(now, quick.length, "four quick presses");
    assert.equal(now.appearance.hat, "purple");
    now = await backThrice(now, "four quick presses");
    assert.equal(now.appearance.hat, "rust");
    // The picture is higher or lower with the look, and a baby has no beard to choose: Undo still stays where it was.
    now = await anew("old");
    await choose("Hat", "Rust", "Blue");
    await choose("Extras", "Umbrella");
    await choose("Hat", "Green");
    now = await counts(now, 4, "an umbrella among the hats");
    now = await backThrice(now, "an umbrella among the hats");
    assert.equal(now.appearance.hat, "rust");
    assert.equal(inOrder(now.appearance.accessories), "");
    now = await anew("grown");
    await choose("Age", "Baby", "Young", "Old");
    await choose("Beard");
    now = await counts(now, 3, "three ages");
    now = await backThrice(now, "three ages with Beard open");
    assert.equal(now.appearance.age, "grown");
    await press(editor.getByRole("button", { name: "Surprise me" }));
    const surprised = await counts(now, 1, "Surprise me");
    assert.notDeepEqual(surprised.appearance, now.appearance);
    await picture("surprised");

    await page.reload();
    await appTakesInput(page);
    await toPage(page);
    await pageRests(page);
    await shows(figure, surprised, "the page after a reload");
    await picture("reloaded");
    await toChat(page);
    await shows(head, surprised, "the chat's head after a reload");
    await picture("chat");
    assert.equal((await saved()).revision, surprised.revision, "nothing else was saved");
    return width;
  } catch (error) {
    await picture("failed");
    throw error;
  } finally {
    await context.close();
  }
}

/** Meet your first Heinzel (step 7 of the setup) on a phone, scrolled so that the figure is half in view: a new look of
 * another height moves nothing under the finger. Chromium would anchor its scroll to the figure and move the pane. */
async function meet(browser) {
  const context = await browser.newContext({
    serviceWorkers: "block",
    viewport: { width: 390, height: 844 },
    hasTouch: true,
    isMobile: true,
  });
  const page = await context.newPage();
  page.setDefaultTimeout(scaled(15_000));
  const press = (target) => target.tap();
  const picture = async (what) => {
    if (pictures) await page.screenshot({ path: `${pictures}/${what}-${engine}-390.png` });
  };
  try {
    const to = new URL(address);
    await openAppWithSetupClosed(page, to);
    to.searchParams.set("onboarding", "");
    await page.evaluate(() =>
      localStorage.setItem("hz.onboarding", JSON.stringify({ step: "you", visited: [], closed: true })),
    );
    await page.goto("about:blank");
    await page.goto(to.href);
    const setup = page.getByRole("dialog", { name: "Set up hz" });
    await setup.waitFor();
    for (let step = 1; step < 7; step += 1) {
      await setup.getByText(`Step ${step} of 7`).waitFor();
      await press(setup.getByRole("button", { name: /^(Next|Skip)/ }).last());
    }
    await setup.getByText("Step 7 of 7").waitFor();
    // The same new looks in every run, young and old, so high and low figures.
    await page.evaluate(() => {
      let seed = 1;
      Math.random = () => {
        seed = (seed * 48_271) % 2_147_483_647;
        return seed / 2_147_483_647;
      };
    });
    const surprise = setup.getByRole("button", { name: "Surprise me" });
    const figure = setup.locator('svg[data-view="full"]').first();
    for (const top of [240, 270]) {
      await surprise.evaluate((button, top) => {
        let pane = button.parentElement;
        while (pane.scrollHeight <= pane.clientHeight || !/auto|scroll/.test(getComputedStyle(pane).overflowY))
          pane = pane.parentElement;
        pane.scrollTop += button.getBoundingClientRect().top - top;
      }, top);
      await page.waitForTimeout(300);
      const box = await surprise.boundingBox();
      assert.ok(Math.abs(box.y - top) < 2, `the page is scrolled: ${box.y}`);
      const spot = [box.x + box.width / 2, box.y + box.height / 2];
      const heights = [];
      // Until the figure's height has changed a few times: without that the presses say nothing.
      for (let count = 1; count <= 30; count += 1) {
        await page.touchscreen.tap(...spot);
        await page.waitForTimeout(150);
        assert.deepEqual(await surprise.boundingBox(), box, `"Surprise me" at ${top} stays after ${count} presses`);
        heights.push(Math.round((await figure.boundingBox()).height));
      }
      assert.ok(new Set(heights).size > 1, "the figure was higher and lower");
    }
    await picture("meet-scrolled");
    return 390;
  } catch (error) {
    await picture("meet-failed");
    throw error;
  } finally {
    await context.close();
  }
}

const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
try {
  const widths = [];
  if (session === "-") widths.push(await meet(browser));
  else for (const width of [1280, 390]) widths.push(await walk(browser, width));
  console.log(JSON.stringify({ engine, widths }));
} catch (error) {
  process.stderr.write(
    `${String(error?.stack ?? error).replaceAll(decodeURIComponent(token), "<redacted-session>")}\n`,
  );
  process.exitCode = 1;
} finally {
  await browser.close();
}
