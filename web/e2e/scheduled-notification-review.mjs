import assert from "node:assert/strict";
import {
  cardTakesPresses,
  openChatJourney,
  pressOnCard,
  recurringTurns,
  runDaemonTurn,
  startChatJourney,
  tick,
  toChat,
  toPage,
} from "./chat-ready.mjs";

const { axe, browser, context, page, token, url } = await openChatJourney();
try {
  await startChatJourney(page, url);
  await toChat(page);
  await page.getByRole("button", { name: "Send" }).click();
  await page.getByText("Read complete.").waitFor({ timeout: 30000 });
  await toPage(page);
  const terms = page.getByRole("region", { name: "Proposed Heinzel terms" });
  await pressOnCard(terms.getByRole("button", { name: "Review these terms" }));
  await pressOnCard(terms.getByRole("button", { name: "Do it" }));
  await terms.getByText("These exact terms were accepted.").waitFor();
  const panel = page.getByRole("region", { name: "Connected read review" });
  await panel.getByLabel("Read operation").selectOption("calendar.events");
  await panel
    .getByLabel("Fixed arguments (JSON)")
    .fill(JSON.stringify({ window: { since: "2026-01-01T00:00:00Z", until: "2026-01-02T00:00:00Z" } }));
  await pressOnCard(panel.getByRole("button", { name: "Prepare review" }));
  await panel.getByText("Account: fixture-account").waitFor();
  await pressOnCard(panel.getByRole("button", { name: "Review access" }));
  await panel.getByRole("heading", { name: "Review connected read" }).waitFor();
  await cardTakesPresses(panel);
  await page.evaluate(axe);
  const violations = await panel.evaluate(async (node) => (await window.axe.run(node)).violations.map(({ id }) => id));
  assert.deepEqual(violations, []);
  await pressOnCard(panel.getByRole("button", { name: "Do it" }));
  await panel.getByText(/Recorded state: approved/).waitFor();
  const schedule = recurringTurns(page);
  await schedule.getByText("Recurring Heinzel turns", { exact: true }).click();
  const consent = await schedule.getByRole("checkbox", { name: /Allow the separately approved calendar.events/ });
  assert.equal(await consent.isChecked(), false);
  await consent.check();
  const notification = schedule.getByRole("checkbox", { name: /Allow this Heinzel to queue local notifications/ });
  assert.equal(await notification.isChecked(), false);
  await notification.check();
  await schedule.getByLabel("Every (minutes)").fill("60");
  await schedule.getByLabel("Requests per turn").fill("4");
  await pressOnCard(schedule.getByRole("button", { name: "Propose recurring turns" }));
  await pressOnCard(schedule.getByRole("button", { name: "Review this schedule" }));
  const card = schedule.getByRole("heading", { name: "Review Heinzel schedule" }).locator("../..");
  assert.match((await card.textContent()) ?? "", /fixture-account/);
  assert.match((await card.textContent()) ?? "", /fixture-read/);
  assert.match((await card.textContent()) ?? "", /max_per_24h/);
  assert.match((await card.textContent()) ?? "", /topic_cooldown_seconds/);
  assert.doesNotMatch((await card.textContent()) ?? "", /approval_proof/);
  await cardTakesPresses(schedule);
  await page.evaluate(axe);
  const scheduleViolations = await schedule.evaluate(async (node) =>
    (await window.axe.run(node)).violations.map(({ id }) => id),
  );
  assert.deepEqual(scheduleViolations, []);
  await pressOnCard(schedule.getByRole("button", { name: "Do it" }));
  await schedule.getByText(/approved; the daemon must be running/i).waitFor();
  const session = new URLSearchParams(page.url().split("?")[1]).get("chat");
  assert.ok(session);
  await runDaemonTurn(page, process.argv[4], session);
  const activity = page.getByRole("region", { name: "Scheduled notification activity" });
  await activity.getByText("Fictional title").waitFor({ timeout: 30000 });
  assert.match((await activity.textContent()) ?? "", /model-chosen/);
  if (process.argv[5] === "uncertain") {
    const inspect = activity.getByRole("button", { name: "Inspect or set aside outcome" });
    assert.equal(await inspect.isEnabled(), false);
    await tick(activity.getByRole("checkbox", { name: /I understand this notice may already have been queued/ }));
    await inspect.click();
    await activity.getByText(/Topic: example · abandoned/).waitFor();
  } else {
    await activity.getByText(/queued; not confirmed shown/).waitFor();
  }
  await cardTakesPresses(activity);
  await page.evaluate(axe);
  const activityViolations = await activity.evaluate(async (node) =>
    (await window.axe.run(node)).violations.map(({ id }) => id),
  );
  assert.deepEqual(activityViolations, []);
  assert.equal(await activity.evaluate((node) => node.scrollWidth > node.clientWidth), false);
  console.log(JSON.stringify({ accepted: true }));
} catch (error) {
  const message = error instanceof Error ? (error.stack ?? error.message) : String(error);
  const visible =
    (await page
      .locator("body")
      .textContent()
      .catch(() => "")) ?? "";
  const safe = `${message}\n${visible}`.replaceAll(decodeURIComponent(token), "<redacted-session>");
  process.stderr.write(`${safe}\n`);
  process.exitCode = 1;
} finally {
  await context.close();
  await browser.close();
}
