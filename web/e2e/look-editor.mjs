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
  ["Hat", "No hat", { hat_kind: "none" }],
  // A colour puts a hat on again: pressed without one it showed nothing.
  ["Hat", "Teal", { hat: "teal", hat_kind: null }],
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
  let sent = 0;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/heinzel/profile") sent += 1;
  });
  page.on("response", async (response) => {
    if (new URL(response.url()).pathname === "/api/heinzel/profile" && response.status() !== 200)
      refused.push(`${response.status()} ${await response.text().catch(() => "")}`);
  });
  const press = (target, options) => (phone ? target.tap(options) : target.click(options));
  const picture = async (what) => {
    if (pictures) await page.screenshot({ path: `${pictures}/${what}-${engine}-${width}.png` });
  };
  const header = page.locator("main header");
  const figure = header.locator('svg[data-view="full"]').first();
  const head = page
    .getByRole("complementary", { name: "Chat" })
    .getByRole("button", { name: /^Customize / })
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
  const counts = async (before, count, what, { words = "Saved", there = () => true } = {}) => {
    const until = Date.now() + scaled(10_000);
    let now = await saved();
    while ((now.revision < before.revision + count || !there(now.appearance)) && Date.now() < until) {
      await page.waitForTimeout(50);
      now = await saved();
    }
    assert.deepEqual(refused, [], what);
    assert.ok(
      now.revision >= before.revision + count && there(now.appearance),
      `hz has saved ${what} at ${width}px (revision ${before.revision} → ${now.revision}, ${JSON.stringify(now.appearance)})`,
    );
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
    for (const value of values) {
      const role = part === "Extras" ? "checkbox" : "radio";
      await press(editor.getByRole(role, { name: value, exact: true }));
      // A missed selection must fail here, before a later choice can hide it from the Undo check.
      await editor.getByRole(role, { name: value, exact: true, checked: true }).waitFor();
      if (part === "Hat") assert.equal(await figure.getAttribute("data-hat"), value.toLowerCase());
    }
  };
  /** Undo stays under the finger: three presses on the spot where it stood first take back three looks. */
  const backThrice = async (before, what, steps, pending = false) => {
    const undo = header.getByRole("button", { name: "Undo", exact: true });
    // A button can intersect the viewport while a fixed bar covers it. Locate an actionable
    // starting point once, then keep the pointer on that spot for all three presses.
    await undo.evaluate((button) => button.scrollIntoView({ block: "center", behavior: "instant" }));
    await press(undo, { trial: true });
    const box = await undo.boundingBox();
    const spot = [box.x + box.width / 2, box.y + box.height / 2];
    await picture(`undo-before-${what.replaceAll(" ", "-")}`);
    let now = before;
    for (const [index, step] of steps.entries()) {
      const where = `press ${index + 1} after ${what} at ${width}px`;
      assert.ok(
        await undo.evaluateAll(
          (buttons, [x, y]) => buttons.some((button) => button.contains(document.elementFromPoint(x, y))),
          spot,
        ),
        `Undo still takes ${where}`,
      );
      const receipt = await undo.evaluateHandle((button) => {
        const press = { clicks: 0 };
        button.addEventListener("click", () => press.clicks++, { once: true });
        return press;
      });
      await (phone ? page.touchscreen.tap(...spot) : page.mouse.click(...spot));
      // The final Undo can remove its own button. Observe the click independently of the DOM.
      await page.waitForFunction((press) => press.clicks === 1, receipt);
      await receipt.dispose();
      await shows(figure, { appearance: { ...before.appearance, ...step } }, `the figure after ${where}`);
      if (pending) continue;
      now = await counts(now, 1, where, {
        words: "Back as it was",
        there: (appearance) =>
          Object.entries(step).every(([field, value]) =>
            field === "accessories" ? inOrder(appearance[field]) === inOrder(value) : appearance[field] === value,
          ),
      });
    }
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
        assert.deepEqual(now.appearance[field] ?? null, one, `${part}: ${value}`);
    }
    const part = (name) =>
      editor.getByRole("radiogroup", { name: "What to change" }).getByRole("radio", { name, exact: true });
    const age = async (name) => {
      await press(part("Age"));
      await press(editor.getByRole("radio", { name, exact: true }));
      now = await counts(now, 1, `Age: ${name}`);
    };
    await age("Baby");
    await press(part("Hat"));
    await editor.getByText("A baby wears no hat yet.", { exact: true }).waitFor();
    assert.equal(await editor.getByRole("radio", { name: "Teal", exact: true }).count(), 0, "no choice shows nothing");
    await picture("baby-hat");
    await age("Old");
    await picture("every-part");
    // Quick presses, none of which waits for the one before: all of the window shows the last one at once, it stays, and
    // those in between that hz had not begun are not sent.
    await press(
      editor.getByRole("radiogroup", { name: "What to change" }).getByRole("radio", { name: "Hat", exact: true }),
    );
    const quick = ["Rust", "Blue", "Green", "Ochre", "Rust", "Grey", "Teal", "Blue", "Green", "Purple"];
    sent = 0;
    const hats = await Promise.all(
      quick.map((name) => editor.getByRole("radio", { name, exact: true }).elementHandle()),
    );
    // hz gets none of them before the figures were looked at: what they wear is the press alone.
    const looked = Promise.withResolvers();
    const save = "**/api/heinzel/profile";
    await page.route(save, async (route) => {
      await looked.promise;
      await route.continue();
    });
    const drawings = await Promise.all((phone ? [] : [figure, head]).map((drawing) => drawing.elementHandle()));
    const worn = await page.evaluate(
      async ([radios, figures]) => {
        for (const radio of radios) radio.click();
        const seen = [];
        const until = performance.now() + 100;
        do {
          await new Promise((drawn) => requestAnimationFrame(drawn));
          seen.push(figures.map((each) => each.getAttribute("data-hat")).join());
        } while (performance.now() < until);
        return seen;
      },
      [hats, drawings],
    );
    if (!phone) assert.equal(worn.at(-1), "purple,purple", `every figure has the last press at once, not ${worn}`);
    looked.resolve();
    now = await counts(now, 1, "ten quick presses", { there: ({ hat }) => hat === "purple" });
    await page.waitForTimeout(300);
    await page.unroute(save);
    assert.equal((await saved()).appearance.hat, "purple", "the last press stays");
    assert.ok(sent <= 3, `ten quick presses are few calls, not ${sent}`);
    // Undo takes back one after the other, also what was pressed so quickly that hz never heard of it.
    const backwards = [{ hat: "green" }, { hat: "blue" }, { hat: "teal" }];
    // Hold the first save through all three gestures. No reply can stand in for the local drawing.
    const release = Promise.withResolvers();
    let held = false;
    const hold = async (route) => {
      held = true;
      await release.promise;
      await route.continue();
    };
    await page.route(save, hold);
    try {
      await backThrice(now, "ten quick presses", backwards, true);
      assert.equal((await saved()).appearance.hat, "purple", "the three changes are still local");
      assert.ok(held, "an Undo save is pending");
    } finally {
      release.resolve();
    }
    now = await counts(now, 1, "three Undo presses before the first answer", {
      words: "Back as it was",
      there: ({ hat }) => hat === "teal",
    });
    await page.unroute(save, hold);
    // Repeat with a server acknowledgement and a new revision for each gesture.
    await choose("Hat", "Blue", "Green", "Purple");
    now = await counts(now, 1, "three hats", { there: ({ hat }) => hat === "purple" });
    now = await backThrice(now, "three hats", backwards);
    // The picture is higher or lower with the look, and a baby has no beard to choose: Undo still stays where it was.
    now = await anew("old");
    await choose("Hat", "Rust", "Blue");
    await choose("Extras", "Umbrella");
    await choose("Hat", "Green");
    now = await counts(now, 1, "an umbrella among the hats", {
      there: ({ hat, accessories }) => hat === "green" && inOrder(accessories) === "umbrella",
    });
    now = await backThrice(now, "an umbrella among the hats", [
      { hat: "blue", accessories: ["umbrella"] },
      { hat: "blue", accessories: [] },
      { hat: "rust", accessories: [] },
    ]);
    assert.equal(now.appearance.hat, "rust");
    assert.equal(inOrder(now.appearance.accessories), "");
    now = await anew("grown");
    await choose("Age", "Baby", "Young", "Old");
    await choose("Beard");
    now = await counts(now, 1, "three ages", { there: ({ age }) => age === "old" });
    now = await backThrice(now, "three ages with Beard open", [{ age: "young" }, { age: "baby" }, { age: "grown" }]);
    assert.equal(now.appearance.age, "grown");
    await choose("Hat");
    now = await saved();
    // Somebody else changes another part, and the press comes before this window has heard of it.
    const beard = { ...now.appearance, beard: "long" };
    await asked("/api/heinzel/profile", {
      request_id: crypto.randomUUID(),
      expected_revision: now.revision,
      appearance: beard,
    });
    await press(editor.getByRole("radio", { name: "Teal", exact: true }));
    now = await counts(now, 2, "a press right after a change elsewhere", { there: ({ hat }) => hat === "teal" });
    assert.equal(now.appearance.beard, "long", "what the other one changed stays");
    await picture("after-elsewhere");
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
      let height = (await figure.boundingBox()).height;
      for (let count = 1; count <= 30; count++) {
        const umbrella = count % 2 === 1;
        // An old Heinzel with an umbrella grows its viewBox. Pin only this click's dice so an
        // unrelated consumer of Math.random can't change the sequence.
        await surprise.evaluate((button, withUmbrella) => {
          button.addEventListener(
            "click",
            () => {
              const random = Math.random;
              let rolls = 0;
              Math.random = () => (withUmbrella && rolls++ > 0 ? 0.05 : 0.95);
              setTimeout(() => {
                Math.random = random;
              }, 0);
            },
            { capture: true, once: true },
          );
        }, umbrella);
        await page.touchscreen.tap(...spot);
        const accessories = umbrella ? '[data-accessories~="umbrella"]' : ':not([data-accessories~="umbrella"])';
        await figure.and(page.locator(`[data-age="old"]${accessories}`)).waitFor();
        await page.evaluate(
          () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
        );
        const next = (await figure.boundingBox()).height;
        assert.ok(umbrella ? next > height : next < height, "the rendered figure changes height on each press");
        assert.deepEqual(await surprise.boundingBox(), box, `"Surprise me" stays at ${top} with umbrella=${umbrella}`);
        height = next;
      }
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
