// Whatever changes a Heinzel is told once and seen everywhere (ADR 0255): a real hz, eight windows of one browser, one of
// them with the chat, and a phone. A little proxy stands between them and hz, so that the walk can count the streams,
// let one fall silent and cut every line, as sleep, another network or a restart of hz do.
// Usage: node e2e/heinzel-news.mjs LINK SESSION chromium|webkit; HZ_NEWS_PICTURES: a folder for pictures.
import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import http from "node:http";
import { chromium, webkit } from "playwright-core";
import { openAppWithSetupClosed } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const [link, session, engine = "chromium"] = process.argv.slice(2);
const hz = new URL(link);
const token = decodeURIComponent(/(?:^#|&)token=([^&]+)/.exec(hz.hash)?.[1] ?? "");
const pictures = process.env.HZ_NEWS_PICTURES;
if (pictures) mkdirSync(pictures, { recursive: true });
const WINDOWS = 8;

// Between the browsers and hz ----------------------------------------------------------------------------------------

const streams = new Set();
let [silent, away] = [false, false];
const proxy = http.createServer((request, answer) => {
  if (away) return answer.destroy();
  const here = `http://${request.headers.host}`;
  const headers = Object.fromEntries(
    Object.entries(request.headers).map(([name, value]) => [name, String(value).replace(here, hz.origin)]),
  );
  headers.host = hz.host;
  const { method, url } = request;
  const on = http.request({ hostname: hz.hostname, port: hz.port, method, path: url, headers }, (said) => {
    answer.writeHead(said.statusCode, said.headers);
    if (!url.startsWith("/api/system/notify/stream")) return said.pipe(answer);
    const stream = { deaf: silent, agent: request.headers["user-agent"] };
    streams.add(stream);
    // A stream that fell silent stays so, as a line does that nobody closed; the next one may be fine.
    said.on("data", (bytes) => stream.deaf || answer.write(bytes));
    said.on("end", () => answer.end());
    answer.on("close", () => {
      streams.delete(stream);
      on.destroy();
    });
  });
  on.on("error", () => answer.destroy());
  request.pipe(on);
});
await new Promise((done) => proxy.listen(0, "127.0.0.1", done));
const root = `http://127.0.0.1:${proxy.address().port}`;

// Somebody else: the CLI, another device ------------------------------------------------------------------------------

const ask = async (path, body) => {
  const response = await fetch(`${hz.origin}/api/heinzel/${path}`, {
    method: body ? "POST" : "GET",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    ...(body && { body: JSON.stringify(body) }),
  });
  assert.equal(response.status, 200, `${path}: ${response.status}`);
  return response.json();
};
let request = 0;
const now = () => ask(`session?session_id=${session}`);
async function wears(hat) {
  const { name, appearance, profile_revision } = await now();
  request += 1;
  const body = { session_id: session, request_id: `elsewhere-${request}`, expected_revision: profile_revision, name };
  await ask("profile", { ...body, appearance: { ...appearance, hat } });
}

// The windows ---------------------------------------------------------------------------------------------------------

const browser = await { chromium, webkit }[engine].launch({ headless: true });
const errors = [];
const reads = new Map();
/** The whole look, as a figure says it: a surprise can have the hat and the shirt of the one before. */
const PARTS = "age beard hat hatKind hair hairStyle shirt pattern trousers boots build accessories".split(" ");
/** In each window, from its first moment: which looks its figures wear, and when that became another one. */
function record(parts) {
  window.hzLooks = [];
  const look = () => {
    const figures = document.querySelectorAll("main header svg[data-view], .chat-panel-header svg[data-view]");
    const worn = [...new Set([...figures].map(({ dataset }) => parts.map((part) => dataset[part]).join()))].join(" ");
    if (worn !== window.hzLooks.at(-1)?.worn) window.hzLooks.push({ at: Date.now(), worn });
  };
  new MutationObserver(look).observe(document, { subtree: true, childList: true, attributes: true });
}
async function open(context, path) {
  const page = await context.newPage();
  await page.addInitScript(record, PARTS);
  page.on("pageerror", (error) => errors.push(String(error)));
  reads.set(page, []);
  page.on("request", (one) => {
    const { pathname } = new URL(one.url());
    if (pathname.startsWith("/api/") && !pathname.endsWith("/notify/stream")) reads.get(page).push(pathname);
  });
  const url = new URL(path, root);
  url.hash = hz.hash;
  await openAppWithSetupClosed(page, url);
  return page;
}
/** Each figure of the Heinzel on this page wears exactly this, and there is at least one. */
const wearing = (page, look) =>
  page.evaluate((wanted) => {
    const figures = [...document.querySelectorAll("main header svg[data-view], .chat-panel-header svg[data-view]")];
    const same = ({ dataset }) => Object.entries(wanted).every(([part, one]) => dataset[part] === one);
    return figures.length > 0 && figures.every(same);
  }, look);
/** How long it took until every window showed it. */
async function everywhere(pages, look, step, most, began = performance.now()) {
  let left = pages;
  while (left.length) {
    const there = await Promise.all(left.map((page) => wearing(page, look)));
    left = left.filter((_, at) => !there[at]);
    if (left.length && performance.now() - began > scaled(most)) {
      if (pictures) await left[0].screenshot({ path: `${pictures}/failed-${step}-${engine}.png` });
      assert.fail(`${step}: ${left.length} of ${pages.length} windows still show another look after ${most} ms`);
    }
  }
  return Math.round(performance.now() - began);
}
/** How long after `began` the last window wore its look for good, and all the same one, by the windows' own records: an
 * old look that came back counts, and that this walk came late to see it doesn't. */
async function wornAfter(pages, began) {
  const last = await Promise.all(pages.map((page) => page.evaluate(() => window.hzLooks.at(-1))));
  assert.equal(new Set(last.map(({ worn }) => worn)).size, 1, `the windows wear one look: ${JSON.stringify(last)}`);
  const after = last.map(({ at }) => Math.round(at - began));
  assert.ok(Math.min(...after) >= -5, `each window drew this press: ${after} ms`);
  return after;
}
const until = async (true_, why) => {
  const end = Date.now() + scaled(20_000);
  while (!(await true_())) {
    assert.ok(Date.now() < end, why);
    await new Promise((done) => setTimeout(done, 50));
  }
};
const middle = (some) => some.toSorted((a, b) => a - b)[Math.floor(some.length / 2)];
/** What stands in more than half of these lists, and as often as in most of them. */
const common = (lists) => {
  const times = (list, path) => list.filter((one) => one === path).length;
  return [...new Set(lists.flat())].flatMap((path) => Array(middle(lists.map((list) => times(list, path)))).fill(path));
};
const quiet = () => new Promise((done) => setTimeout(done, 1_000));
/** What a window reads as it opens is all there: what is left is less than one read a second, by the clock. */
const settled = async (pages) => {
  let last = [];
  await until(async () => {
    for (const page of pages) reads.get(page).length = 0;
    await quiet();
    last = pages.map((page) => [...reads.get(page)]);
    return last.flat().length < pages.length;
  }, "the windows never get quiet").catch((error) => assert.fail(`${error.message}: ${JSON.stringify(last)}`));
};
/** What each window asked hz for while `does` ran and for a second after it. */
async function asked(pages, does) {
  for (const page of pages) reads.get(page).length = 0;
  const answer = await does();
  await quiet();
  return [answer, pages.map((page) => [...reads.get(page)])];
}

const took = {};
try {
  const context = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 900 } });
  const phones = await browser.newContext({
    ...{ serviceWorkers: "block", viewport: { width: 390, height: 844 }, hasTouch: true },
    ...(engine === "chromium" ? { isMobile: true } : {}),
  });
  const windows = [await open(context, `/heinzel/${session}?chat=${session}`)];
  while (windows.length < WINDOWS) windows.push(await open(context, `/heinzel/${session}`));
  const phone = await open(phones, `/heinzel/${session}`);
  const all = () => [...windows, phone];
  const [mine] = windows;

  await everywhere(all(), { hat: "green" }, "begins", 30_000);
  // Eight streams would leave no line for a press: a browser opens six to one hz.
  await until(() => streams.size === 2, `one stream for each browser, not ${streams.size}`);

  await settled(all());

  // With nothing told nobody reads the same again and again.
  for (const page of all()) reads.get(page).length = 0;
  for (let second = 0; second < 5; second += 1) await quiet();
  for (const page of all()) {
    const paths = reads.get(page);
    const often = paths.filter((path) => paths.filter((one) => one === path).length > 2);
    assert.deepEqual(often, [], "read again and again");
  }

  // Changed elsewhere: at once in all windows, and nobody reads the Heinzel for it.
  const elsewhere = [];
  // What was read for it: most windows read that, or read it after most presses. The rest is read by the clock.
  const reading = { elsewhere: new Set(), pressed: [] };
  const HATS = ["blue", "purple", "rust", "teal", "blue"];
  for (const hat of HATS) {
    const [ms, by] = await asked(all(), async () => {
      await wears(hat);
      return everywhere(all(), { hat }, "elsewhere", 5_000);
    });
    elsewhere.push(ms);
    for (const path of common(by)) reading.elsewhere.add(path);
    assert.ok(!by.flat().includes("/api/heinzel/session"), "its look stands in the news");
  }
  took.elsewhere = middle(elsewhere);
  took.reads = [...reading.elsewhere];
  assert.ok(took.reads.length <= 3, `reads after a change elsewhere: ${took.reads}`);
  // No card is open here: then neither answer draws the look, and reading them in every window only keeps hz busy.
  const needless = ["/api/heinzel/jobs", "/api/heinzel/latest-profile-proposal"];
  const none = (paths, when) =>
    assert.deepEqual(
      paths.filter((path) => needless.includes(path)),
      [],
      when,
    );
  none(took.reads, "read for a look alone");
  if (pictures) {
    await mine.screenshot({ path: `${pictures}/elsewhere-computer-${engine}.png` });
    await phone.screenshot({ path: `${pictures}/elsewhere-phone-${engine}.png` });
  }

  // Pressed in one window: there at once, and as fast in the others.
  const main = mine.getByRole("main");
  await main.getByRole("button", { name: "Change the look", exact: true }).click();
  const surprise = main.getByRole("button", { name: "Surprise me", exact: true });
  await surprise.waitFor();
  await settled(all());
  const refused = [];
  mine.on("response", async (one) => {
    if (one.url().endsWith("/api/heinzel/profile") && !one.ok()) refused.push(await one.text());
  });
  /** So many presses, one right after the other, and the look the last one gave: hz has it, whatever came before. */
  const presses = async (many) => {
    for (let each = 0; each < many; each += 1) await surprise.click();
    const last = await main
      .locator("header svg[data-view]")
      .first()
      .evaluate(async (figure, parts) => {
        // The click is over before the page has drawn it.
        for (let frame = 0; frame < 2; frame += 1) await new Promise((done) => requestAnimationFrame(done));
        return Object.fromEntries(parts.map((part) => [part, figure.dataset[part]]));
      }, PARTS);
    let has = null;
    await until(async () => {
      has = (await now()).appearance;
      return has.hat === last.hat && has.shirt === last.shirt;
    }, "hz has the last press").catch((error) =>
      assert.fail(`${error.message}: shown ${last.hat}/${last.shirt}, kept ${has?.hat}/${has?.shirt}, no: ${refused}`),
    );
    return last;
  };
  // Counted from the moment the window got the click (`timeStamp`: also what it then waits for the page to be free) until
  // the last window drew it, both by the windows' own clocks. What the browser driver does before it clicks, and until it
  // looks again, is no wait of a person: it is told beside it.
  await mine.evaluate(() =>
    document.addEventListener("click", (event) => (window.hzClicked = performance.timeOrigin + event.timeStamp), true),
  );
  const pressed = [];
  const [before, noticed, windowsTook] = [[], [], []];
  for (let each = 0; each < 3; each += 1) {
    const [ms, [paths]] = await asked(all(), async () => {
      const called = Date.now();
      const last = await presses(1);
      const clicked = await mine.evaluate(() => window.hzClicked);
      assert.ok(clicked >= called - 5 && clicked <= Date.now(), `the click of this press: ${clicked - called} ms`);
      before.push(Math.round(clicked - called));
      await everywhere(all(), last, "a press", 5_000);
      noticed.push(Math.round(Date.now() - clicked));
      const after = await wornAfter(all(), clicked);
      windowsTook.push(after);
      return Math.max(...after);
    });
    pressed.push(ms);
    reading.pressed.push(paths);
  }
  took.press = middle(pressed);
  took["before the click"] = before;
  took["seen by the walk"] = noticed;
  took["reads after a press"] = common(reading.pressed);
  none(took["reads after a press"], "read for a press on the look");
  assert.ok(took["reads after a press"].length <= 6, `reads after a press: ${JSON.stringify(reading.pressed)}`);

  // Pressed faster than hz answers: what was pressed last stays.
  const last = await presses(10);
  took.quick = await everywhere(all(), last, "quick presses", 10_000);
  await quiet();
  await everywhere(all(), last, "quick presses, a second later", 1_000);

  // A page a Heinzel made has an origin of its own, and hears nothing of what the windows tell each other.
  const heard = await phone.evaluate(async () => {
    const [{ name }] = (await navigator.locks.query()).held.filter((one) => one.name.startsWith("hz.news."));
    const frame = document.createElement("iframe");
    frame.sandbox.add("allow-scripts");
    document.body.append(frame);
    window.hzNewsName = name;
    window.hzNewsHeard = 0;
    new BroadcastChannel(name).onmessage = () => (window.hzNewsHeard += 1);
    return name;
  });
  const frame = phone.frames().at(-1);
  await frame.evaluate((name) => {
    window.heard = 0;
    try {
      new BroadcastChannel(name).onmessage = () => (window.heard += 1);
    } catch {
      // A browser that doesn't even let it open one.
    }
  }, heard);
  await wears("ochre");
  await everywhere(all(), { hat: "ochre" }, "beside a made page", 5_000);
  await until(() => phone.evaluate(() => window.hzNewsHeard > 0), "the windows of a browser hear each other");
  assert.equal(await frame.evaluate(() => window.heard), 0, "a made page heard the news");

  // The window that reads the stream is closed: another one goes on, and nobody misses anything.
  windows.pop();
  const [reader] = windows.splice(0, 1);
  await reader.close();
  await wears("slate");
  took["reader closed"] = await everywhere(all(), { hat: "slate" }, "the reader closed", 10_000);
  await until(() => streams.size === 2, `still one stream for each browser, not ${streams.size}`);

  // A stream falls silent, and no line breaks: as after sleep.
  for (const stream of streams) stream.deaf = true;
  await wears("purple");
  took.silent = await everywhere(all(), { hat: "purple" }, "a silent stream", 12_000);

  // hz is away for two seconds.
  away = true;
  proxy.closeAllConnections();
  await wears("rust");
  await new Promise((done) => setTimeout(done, 2_000));
  away = false;
  took.away = await everywhere(all(), { hat: "rust" }, "hz was away", 15_000);

  const [again] = windows;
  await wears("teal");
  await again.reload();
  took.reload = await everywhere(all(), { hat: "teal" }, "a reload", 15_000);
  assert.deepEqual(errors, []);
  if (pictures) writeFileSync(`${pictures}/took-${engine}.json`, JSON.stringify({ ...took, elsewhere, pressed }));
  console.log(JSON.stringify(took));
  assert.ok(took.elsewhere <= scaled(600), `elsewhere: ${elsewhere} ms`);
  assert.ok(took.press <= scaled(600), `a press: ${pressed} ms; each window: ${JSON.stringify(windowsTook)}`);
} catch (error) {
  process.stderr.write(
    `${String(error?.stack ?? error).replaceAll(token, "<redacted-session>")}\n${errors.join("\n")}\n`,
  );
  process.exitCode = 1;
} finally {
  await browser.close();
  proxy.closeAllConnections();
  proxy.close();
}
