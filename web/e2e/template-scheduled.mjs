import assert from "node:assert/strict";
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright-core";
import { openDetails, openOrCreateHeinzelWithMessage, recurringTurns } from "./chat-ready.mjs";

const url = new URL(process.argv[2]);
/** The Heinzel in the link (`?chat=`), or the one whose page is open (`/heinzel/<id>`) when the chat opened on it. */
const heinzelOf = (href) => {
  const here = new URL(href);
  return here.searchParams.get("chat") ?? /^\/heinzel\/(hz-[0-9A-Z]{26})/.exec(here.pathname)?.[1] ?? null;
};
const token = /(?:^#|&)token=([^&]+)/.exec(url.hash)?.[1] ?? "";
url.pathname = "/doctor";
const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 900 } });
const page = await context.newPage();
const observed = [];
page.on("response", (response) => {
  const path = new URL(response.url()).pathname;
  if (
    ["/api/heinzel/chat", "/api/stream/heinzel/answer-chat", "/api/heinzel/session"].includes(path) &&
    observed.length < 32
  )
    observed.push({ path, status: response.status() });
});
try {
  await page.goto(url.href);
  await page.locator("#splash").waitFor({ state: "hidden", timeout: 30000 });
  const setup = page.getByRole("dialog");
  await setup.waitFor({ state: "visible", timeout: 5000 }).catch(() => {});
  if (await setup.isVisible().catch(() => false)) await setup.getByRole("button", { name: "Close setup" }).click();
  const sentence = "Help me keep a private summary of my source current";
  // Its fixture already made the Heinzel the template schedules for: the chat opens on it, as for a returning person.
  await openOrCreateHeinzelWithMessage(page, sentence);
  const assistantReply = page.locator('[data-message-speaker="heinzel"]').filter({ hasText: "Done" });
  await assistantReply.waitFor({ timeout: 30000 });
  // The reply is exactly the model's word, rendered as prose beside the Heinzel's face.
  await assistantReply.getByText("Done", { exact: true }).waitFor();
  assert.equal(await assistantReply.locator('svg[data-view="bust"]').count(), 1);
  const terms = page.getByRole("region", { name: "Proposed Heinzel terms" });
  await terms.getByText("Review proposed terms").click();
  await terms.getByText(/Inspect the approved source/).waitFor();
  await terms.getByRole("button", { name: "Review these terms" }).click();
  await terms.getByRole("button", { name: "Confirm", exact: true }).click();
  await terms.getByText("These exact terms were accepted.").waitFor();
  const panel = page.getByRole("region", { name: "Connected read review" });
  await panel.getByLabel("Read operation").selectOption("calendar.events");
  await panel.getByRole("checkbox", { name: /Use a rolling window/ }).check();
  await panel.getByLabel("Lookback seconds").fill("60");
  await panel.getByLabel("Lookahead seconds").fill("600");
  // The display time zone is a picker (hlhg): open it, search, take the match, as a person does.
  await panel.getByRole("button", { name: /^Display time zone:/ }).click();
  await page.getByRole("combobox", { name: "Search time zones" }).fill("Europe/Berlin");
  await page.getByRole("combobox", { name: "Search time zones" }).press("Enter");
  await panel.getByRole("button", { name: /^Display time zone: Berlin · Europe\/Berlin/ }).waitFor();
  await panel.getByLabel("Fixed arguments (JSON)").fill("{}");
  await panel.getByRole("button", { name: "Prepare review" }).click();
  await panel.getByText("Account: account-one").waitFor();
  await panel.getByRole("button", { name: "Review access" }).click();
  await panel.getByRole("heading", { name: "Review connected read" }).waitFor();
  await panel.getByRole("button", { name: "Confirm", exact: true }).click();
  await panel.getByText(/Recorded state: approved/).waitFor();
  const schedule = recurringTurns(page);
  await schedule.getByText("Recurring Heinzel turns", { exact: true }).click();
  const consent = schedule.getByRole("checkbox", { name: /Allow the separately approved calendar.events/ });
  assert.equal(await consent.isChecked(), false);
  await consent.check();
  const notices = schedule.getByRole("checkbox", { name: /Allow this Heinzel to queue local notifications/ });
  assert.equal(await notices.isChecked(), false);
  await notices.check();
  await schedule.getByLabel("Notification deduplication").selectOption("revision");
  await schedule.getByLabel("Requests per turn").fill("4");
  await schedule.getByRole("button", { name: "Propose recurring turns" }).click();
  await schedule.getByRole("button", { name: "Review this schedule" }).click();
  const review = schedule.getByRole("heading", { name: "Review Heinzel schedule" }).locator("../..");
  await review.waitFor();
  await review.getByText(/300/).first().waitFor({ state: "visible" });
  await schedule.getByText(/at most one attempt per source item revision/i).waitFor({ state: "visible" });
  await schedule
    .getByText(/provider-reported.*does not establish complete source history/i)
    .waitFor({ state: "visible" });
  await schedule
    .getByText(/account-one/)
    .first()
    .waitFor({ state: "visible" });
  const directory = process.argv[3];
  writeFileSync(join(directory, "preconfirm.tmp"), "{}");
  renameSync(join(directory, "preconfirm.tmp"), join(directory, "preconfirm.json"));
  for (let i = 0; i < 600 && !existsSync(join(directory, "preconfirm-result.json")); i++)
    await new Promise((resolve) => setTimeout(resolve, 50));
  assert.equal(JSON.parse(readFileSync(join(directory, "preconfirm-result.json"), "utf8")).zero_effects, true);
  await schedule.getByRole("button", { name: "Confirm", exact: true }).click();
  await schedule
    .getByText("Approved; the daemon must be running. A first turn may run in the current interval after approval.", {
      exact: true,
    })
    .waitFor();
  const session = heinzelOf(page.url());
  assert.ok(session, `no Heinzel in ${page.url().split("#")[0]}`);
  writeFileSync(join(directory, "wake.tmp"), JSON.stringify({ session }));
  renameSync(join(directory, "wake.tmp"), join(directory, "wake.json"));
  for (let i = 0; i < 600 && !existsSync(join(directory, "wake-result.json")); i++)
    await new Promise((resolve) => setTimeout(resolve, 50));
  const result = JSON.parse(readFileSync(join(directory, "wake-result.json"), "utf8"));
  assert.equal(result.ok, true, `wake failed: ${result.failure}`);
  await page.reload();
  const composerAfterReload = page.getByLabel(/^Message /);
  const chatTabAfterReload = page.getByRole("tab", { name: "Chat", exact: true });
  await composerAfterReload.or(chatTabAfterReload).first().waitFor({ timeout: 30000 });
  if (!(await composerAfterReload.isVisible())) await chatTabAfterReload.click();
  await openDetails(page);
  assert.equal(heinzelOf(page.url()), session, "the reload keeps the same Heinzel");
  assert.match(result.first_turn_id, /^interactive-/);
  const replies = page.locator('[data-message-speaker="heinzel"], [data-message-speaker="daemon"]');
  const firstWakeReply = replies.nth(result.first_reply_index);
  await firstWakeReply
    .locator("summary")
    .filter({ hasText: /^Tool activity for this reply · \d+ events$/ })
    .click();
  for (const tool of ["connected_read", "notification:send"]) {
    for (const status of ["requested", "completed"])
      await firstWakeReply.getByText(`${tool} · ${status}`, { exact: true }).waitFor({ timeout: 30000 });
  }
  console.log(JSON.stringify({ session, completed: true }));
} catch (error) {
  const message = error instanceof Error ? (error.stack ?? error.message) : String(error);
  const visible = {
    composer: await page
      .getByLabel(/^Message /)
      .isVisible()
      .catch(() => false),
    reply: await page
      .locator('[data-message-speaker="heinzel"]')
      .filter({ hasText: "Done" })
      .isVisible()
      .catch(() => false),
    assistantExcerpt: await page
      .locator('[data-message-speaker="heinzel"]')
      .evaluateAll((nodes) => nodes.slice(0, 3).map((node) => (node.textContent ?? "").slice(0, 200)))
      .catch(() => []),
    proposal: await page
      .getByRole("region", { name: "Proposed Heinzel terms" })
      .isVisible()
      .catch(() => false),
  };
  const diagnostics = `${message}\n${JSON.stringify({ visible, observed })}`;
  process.stderr.write(`${diagnostics.replaceAll(decodeURIComponent(token), "<redacted-session>")}\n`);
  process.exitCode = 1;
} finally {
  await context.close();
  await browser.close();
}
