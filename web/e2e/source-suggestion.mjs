import assert from "node:assert/strict";
import {
  cardTakesPresses,
  openChatJourney,
  openStepsTaken,
  pressOnCard,
  reportJourneyFailure,
  revokeAfterReload,
  startChatJourney,
  toChat,
  toPage,
} from "./chat-ready.mjs";

const { axe, browser, context, page, token, url } = await openChatJourney();
let reviewRequests = 0;
page.on("request", (request) => {
  if (new URL(request.url()).pathname === "/api/heinzel/prepare-suggested-source") reviewRequests++;
});
try {
  await startChatJourney(page, url);
  const panel = page.getByRole("region", { name: "Connected read review" });
  await toChat(page);
  await page.getByRole("button", { name: "Send" }).click();
  await page.getByText("Suggestion recorded.").waitFor({ timeout: 30000 });
  await toPage(page);
  await panel.getByText(/has not contacted a provider/).waitFor();
  await panel.getByText("documents.read", { exact: true }).waitFor();
  assert.equal(reviewRequests, 0, "Suggestion must not contact the provider");
  await pressOnCard(panel.getByRole("button", { name: "Review source" }));
  await panel.getByText("Account: fixture-account").waitFor();
  await pressOnCard(panel.getByRole("button", { name: "Review access" }));
  await panel.getByRole("heading", { name: "Review connected read" }).waitFor();
  await cardTakesPresses(panel);
  await page.evaluate(axe);
  const violations = await panel.evaluate(async (node) => (await window.axe.run(node)).violations.map(({ id }) => id));
  assert.deepEqual(violations, []);
  await pressOnCard(panel.getByRole("button", { name: "Do it" }));
  await panel.getByText(/Recorded state: approved/).waitFor();
  await toChat(page);
  await page.getByLabel(/^Message /).fill("Read the approved source now.");
  await page.getByRole("button", { name: "Send" }).click();
  await page.getByText("Source read finished.").waitFor({ timeout: 30000 });
  await openStepsTaken(page);
  await page.getByText("Approved read: first recorded result.").waitFor();
  await toPage(page);
  await revokeAfterReload(page, panel);
  console.log(JSON.stringify({ accepted: true }));
} catch (error) {
  await reportJourneyFailure(page, token, error);
} finally {
  await context.close();
  await browser.close();
}
