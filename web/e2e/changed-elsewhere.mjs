// A real hz, and two browsers that know nothing of each other: a computer's with the chat beside the page, and a phone's.
// Somebody else changes the Heinzel; each says a line as soon as both show it, and nobody touches either of them.
// Usage: node e2e/changed-elsewhere.mjs LINK SESSION NAME HAT [NAME HAT ...]; HZ_ELSEWHERE_PICTURES: a folder for pictures.
import { chromium } from "playwright-core";
import { openAppWithSetupClosed } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const [link, session, ...looks] = process.argv.slice(2);
const token = /(?:^#|&)token=([^&]+)/.exec(new URL(link).hash)?.[1] ?? "";
const pictures = process.env.HZ_ELSEWHERE_PICTURES;
const browser = await chromium.launch({ headless: true });
const open = async (size, chat, more = {}) => {
  const context = await browser.newContext({ serviceWorkers: "block", viewport: size, ...more });
  const page = await context.newPage();
  const url = new URL(link);
  url.pathname = `/heinzel/${session}`;
  if (chat) url.searchParams.set("chat", session);
  await openAppWithSetupClosed(page, url);
  return page;
};
try {
  const computer = await open({ width: 1280, height: 900 }, true);
  const phone = await open({ width: 390, height: 844 }, false, { hasTouch: true, isMobile: true });
  for (let at = 0; at < looks.length; at += 2) {
    const [name, hat] = looks.slice(at, at + 2);
    for (const [page, places] of [
      [computer, ["main header", ".chat-panel-header", "footer"]],
      [phone, ["main header"]],
    ]) {
      for (const place of places)
        await page
          .locator(`${place} svg[data-view][data-hat="${hat}"]`)
          .first()
          .waitFor({ timeout: scaled(30_000) });
      await page
        .getByRole("heading", { level: 1, name: `Inside ${name}`, exact: true })
        .waitFor({ timeout: scaled(30_000) });
    }
    if (pictures) {
      await computer.screenshot({ path: `${pictures}/elsewhere-${at / 2}-computer.png` });
      await phone.screenshot({ path: `${pictures}/elsewhere-${at / 2}-phone.png` });
    }
    console.log(JSON.stringify({ shown: name }));
  }
} catch (error) {
  process.stderr.write(`${String(error).replaceAll(decodeURIComponent(token), "<redacted-session>")}\n`);
  process.exitCode = 1;
} finally {
  await browser.close();
}
