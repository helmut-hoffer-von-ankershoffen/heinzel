// A plugin view's form (egm): type text and press Send; the dialog shows the exact command; Cancel rejects the
// view's promise and runs nothing; confirming settles it with the operation's result.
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
  await page.getByRole("button", { name: "Send", exact: true }).click();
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
  console.log(JSON.stringify({ result: await status.textContent() }));
} finally {
  await browser.close();
}
