// A plugin view's form (egm): type text and press Send; the dialog shows the exact command; Cancel rejects the
// view's promise and runs nothing; confirming settles it with the operation's result. Then a note that saves on click:
// once it may, its button says so and the key it names saves without the dialog, but not while typing and not from a
// script.
import assert from "node:assert/strict";
import { chromium, webkit } from "playwright-core";

const url = new URL(process.argv[2]);
url.pathname = "/plugins/formdemo/form";
const [, , , engine, viewport] = process.argv;
const size = viewport === "phone" ? { width: 390, height: 844 } : { width: 1280, height: 900 };
const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
const context = await browser.newContext({ serviceWorkers: "block", viewport: size });
const page = await context.newPage();
const TEXT = "Hello from the form, it's me";
const COMMAND = `hz formdemo submit --text 'Hello from the form, it'"'"'s me'`;

async function send() {
  // The chat beside the page has a Send of its own.
  await page.getByRole("main").getByRole("button", { name: "Send", exact: true }).click();
  const dialog = page.getByRole("dialog").filter({ hasText: COMMAND });
  await dialog.waitFor({ timeout: 15000 });
  assert.equal(await dialog.locator("code").first().textContent(), COMMAND);
  return dialog;
}

try {
  await page.goto(url.href);
  await page.locator("#splash").waitFor({ state: "hidden", timeout: 30000 });
  await page.getByRole("heading", { name: "Form demo" }).waitFor({ timeout: 15000 });
  await page.getByLabel("Message", { exact: true }).fill(TEXT);

  let dialog = await send();
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
  const status = page.getByRole("status").filter({ hasText: /^(Result|Rejected):/ });
  await status.waitFor();
  assert.equal(await status.textContent(), "Rejected: Cancelled");

  dialog = await send();
  await dialog.getByRole("button", { name: "Run it", exact: true }).click();
  await page.getByText(`Result: ${JSON.stringify({ received: TEXT })}`, { exact: true }).waitFor({ timeout: 15000 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
  const result = await status.textContent();

  const kept = (count) => page.getByText(`Kept: ${JSON.stringify({ kept: count })}`, { exact: true }).waitFor();
  const asks = page.getByRole("dialog");
  const close = async () => {
    await page.keyboard.press("Escape"); // the dialog that shows what the confirmed write did
    await asks.waitFor({ state: "hidden" });
  };
  await close();
  await page.getByRole("button", { name: "Keep it…", exact: true }).click(); // it says that it asks first
  await asks.getByRole("checkbox", { name: /from now on/i }).check();
  await asks.getByRole("button", { name: /^(Keep|Save|Run)/ }).click();
  await kept(1);
  await close();
  await page.getByRole("button", { name: "Keep it", exact: true }).waitFor(); // and now that it saves
  await page.getByText("The note", { exact: true }).focus();
  await page.keyboard.press("k");
  await kept(2);
  assert.equal(await asks.count(), 0, "the key its button names saves without asking");
  await page.getByLabel("Message", { exact: true }).focus();
  await page.keyboard.press("k");
  assert.equal(await page.getByLabel("Message", { exact: true }).inputValue(), `${TEXT}k`);
  await page
    .getByText("The note", { exact: true })
    .evaluate((note) => note.dispatchEvent(new KeyboardEvent("keydown", { key: "k", bubbles: true })));
  await asks.getByRole("button", { name: "Cancel", exact: true }).click();
  await page.getByText("Rejected: Cancelled", { exact: true }).waitFor();
  console.log(JSON.stringify({ result }));
} finally {
  await browser.close();
}
