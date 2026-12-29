// Two windows of a computer and a phone write to the same Heinzel at nearly the same moment, against a real isolated
// `hz ui` with a scripted model (tests/e2e/web_slow_hz_test.py). Every message gets its answer, nobody is told "Not
// answered", every field stays open, and a second window may send while the answer of the first one runs.
// argv: the app's URL, the browser, the chat. HZ_SCREENSHOTS: a folder for pictures.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium, webkit } from "playwright-core";
import { heinzelComposer, openAppWithSetupClosed, revealChat } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const [address, engine, session] = process.argv.slice(2);
const token = /(?:^#|&)token=([^&]+)/.exec(new URL(address).hash)?.[1] ?? "";
const shots = process.env.HZ_SCREENSHOTS;
if (shots) mkdirSync(shots, { recursive: true });
const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
const errors = [];

async function open(context) {
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  const at = new URL(address);
  at.pathname = "/doctor";
  at.searchParams.set("chat", session);
  await openAppWithSetupClosed(page, at);
  if (page.viewportSize().width < 1000) await revealChat(page);
  await heinzelComposer(page).waitFor();
  return page;
}
const panel = (page) => page.getByRole("complementary", { name: "Chat" });

try {
  const computer = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 900 } });
  const hand = await browser.newContext({
    ...{ serviceWorkers: "block", viewport: { width: 390, height: 844 }, hasTouch: true },
  });
  const pages = { one: await open(computer), two: await open(computer), phone: await open(hand) };
  const words = (name, page) =>
    panel(page).locator('[data-message-speaker="you"]').filter({ hasText: name }).first().waitFor();
  const quiet = (page) =>
    panel(page)
      .locator("[data-streaming], [data-working-line]")
      .first()
      .waitFor({ state: "detached", timeout: scaled(40_000) });
  let said = 0;
  for (const [first, second, gap] of [
    ["one", "two", 0],
    ["one", "phone", 0],
    ["phone", "one", 300],
  ]) {
    const [a, b] = [pages[first], pages[second]];
    const [mine, theirs] = [`Question ${++said}?`, `Question ${++said}?`];
    await heinzelComposer(a).fill(mine);
    await heinzelComposer(b).fill(theirs);
    await heinzelComposer(a).press("Enter");
    await new Promise((done) => setTimeout(done, gap));
    await heinzelComposer(b).press("Enter");
    for (const page of Object.values(pages)) for (const text of [mine, theirs]) await words(text, page);
    for (const [name, page] of Object.entries(pages)) {
      const where = `${name}, after ${first} and ${second} ${gap} ms apart`;
      await quiet(page);
      const last = panel(page).locator("[data-message-speaker]").last();
      // The answer may come a moment after the working line is gone.
      const until = Date.now() + scaled(10_000);
      while ((await last.getAttribute("data-message-speaker")) !== "heinzel" && Date.now() < until)
        await new Promise((done) => setTimeout(done, 50));
      assert.equal(await last.getAttribute("data-message-speaker"), "heinzel", `the last word is an answer: ${where}`);
      assert.ok(await heinzelComposer(page).isEditable(), `one can write on: ${where}`);
      assert.equal(await heinzelComposer(page).inputValue(), "", `what was sent left the field: ${where}`);
      assert.doesNotMatch(await panel(page).textContent(), /Not answered/, where);
      if (shots) await page.screenshot({ path: `${shots}/two-windows-${said}-${name}-${engine}.png` });
    }
  }
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ twoWindows: "verified", engine }));
} catch (error) {
  console.error(String(error.stack ?? error).replaceAll(token, "<redacted-session>"));
  process.exitCode = 1;
} finally {
  await browser.close();
}
