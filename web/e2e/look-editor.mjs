// The look editor on the page of a Heinzel that shows a mood, against a real hz: at least one value of every part, quick
// presses, and "Surprise me", on a desk and on a phone. Each is saved, and seen on the page, in the chat's head and after
// a reload. A made-up hz takes any body: with one, no press counted for days and no walk saw it.
// argv: the app's URL, the Heinzel's id, the engine. HZ_LOOK_PICTURES: a folder for pictures.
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
async function plain() {
  const { revision } = await saved();
  const appearance = { age: "grown", build: "regular" };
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
  const counts = async (before, count, what, there = () => true) => {
    const until = Date.now() + scaled(10_000);
    let now = await saved();
    while ((now.revision < before.revision + count || !there(now.appearance)) && Date.now() < until) {
      await page.waitForTimeout(50);
      now = await saved();
    }
    assert.deepEqual(refused, [], what);
    assert.ok(now.revision >= before.revision + count && there(now.appearance), `hz has saved ${what}`);
    await header.getByText("Saved", { exact: true }).waitFor();
    assert.equal(await header.getByRole("alert").count(), 0, `nothing is said against ${what}`);
    await shows(figure, now, `the page after ${what}`);
    if (!phone) await shows(head, now, `the chat's head after ${what}`);
    return now;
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
    now = await counts(now, 1, "ten quick presses", ({ hat }) => hat === "purple");
    await page.waitForTimeout(300);
    await page.unroute(save);
    assert.equal((await saved()).appearance.hat, "purple", "the last press stays");
    assert.ok(sent <= 3, `ten quick presses are few calls, not ${sent}`);
    // Somebody else changes another part, and the press comes before this window has heard of it.
    const beard = { ...now.appearance, beard: "long" };
    await asked("/api/heinzel/profile", {
      request_id: crypto.randomUUID(),
      expected_revision: now.revision,
      appearance: beard,
    });
    await press(editor.getByRole("radio", { name: "Teal", exact: true }));
    now = await counts(now, 2, "a press right after a change elsewhere", ({ hat }) => hat === "teal");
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

const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
try {
  const widths = [];
  for (const width of [1280, 390]) widths.push(await walk(browser, width));
  console.log(JSON.stringify({ engine, widths }));
} catch (error) {
  process.stderr.write(
    `${String(error?.stack ?? error).replaceAll(decodeURIComponent(token), "<redacted-session>")}\n`,
  );
  process.exitCode = 1;
} finally {
  await browser.close();
}
