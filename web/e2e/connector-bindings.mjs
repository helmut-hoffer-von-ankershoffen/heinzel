// Settings → Connectors: bind every connector capability to one plugin's adapters, then switch mail, calendar,
// documents and tracker to another plugin's and back; after each round a reload shows exactly what was saved.
// Documents and mail take several connectors at once (ADR 0161): a switch per adapter, saved as a list.
// The server refuses restarts (as `make web-dev` does), so each "Restart now" saves and says to restart.
import assert from "node:assert/strict";
import { chromium, webkit } from "playwright-core";

const url = new URL(process.argv[2]);
const [, , , engine, shots] = process.argv;
const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
const context = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 900 } });
const page = await context.newPage();

const TITLES = {
  mail: "Mail",
  calendar: "Calendar",
  documents: "Documents",
  tracker: "Tracker",
  chat: "Chat",
  meetings: "Meetings",
  "code-host": "Code host",
  directory: "Directory",
};
const choice = (capability) => page.getByRole("combobox", { name: TITLES[capability], exact: true });
const SEVERAL = ["documents", "mail"];
/** What Settings calls the adapters of those; for documents one plugin brings two. */
const NAMES = { bridge: "Bridge", "bridge-docs": "Bridge Docs", "bridge-wiki": "Bridge Wiki", other: "Other" };
// The switches themselves, inside the row that is labelled the same.
const switches = (capability) => page.locator(`fieldset[aria-label="${TITLES[capability]}"]`);

async function openConnectors() {
  const connectors = new URL(url); // keeps the session token in the fragment
  connectors.search = "?settings=connectors";
  // The app drops `#token=` from its address, so from its own page this address differs only in the fragment: goto
  // would be a same-document navigation that returns at once, and the app's hashchange reload would then replace the
  // page under the next step. Leave the app first, so every open is a fresh document load.
  await page.goto("about:blank");
  const response = await page.goto(connectors.href);
  assert.ok(response, "Opening Connectors must load a fresh document, not navigate within the old page.");
  await page.locator("#splash").waitFor({ state: "hidden", timeout: 30000 });
  await switches("mail").waitFor({ timeout: 15000 });
  await page.getByText("Loading choices…").first().waitFor({ state: "detached", timeout: 15000 });
}

/** Read the checked switches and their labels from the same render, in display order. */
async function switchedOn(capability) {
  return switches(capability).evaluate((row) =>
    Array.from(row.querySelectorAll('input[type="checkbox"]:checked'), (box) =>
      (box.labels?.[0]?.textContent ?? "").trim(),
    ),
  );
}

async function bind(capability, adapter) {
  const title = TITLES[capability];
  let row;
  if (SEVERAL.includes(capability)) {
    const several = switches(capability);
    // Switch the wanted one on first, then the others off, so it is never none in between.
    await several.getByRole("checkbox", { name: NAMES[adapter], exact: true }).check();
    for (const other of await switchedOn(capability))
      if (other !== NAMES[adapter]) await several.getByRole("checkbox", { name: other, exact: true }).uncheck();
    assert.deepEqual(await switchedOn(capability), [NAMES[adapter]]);
    row = page.locator("li").filter({ has: several });
  } else {
    await choice(capability).selectOption(adapter);
    // Staged, it shows as chosen until applied.
    assert.equal(await choice(capability).inputValue(), adapter);
    row = page.locator("li").filter({ has: choice(capability) });
  }
  assert.equal(await row.count(), 1, title);
  // Settings collects changes that wait for a restart in one bar; it saves them all and restarts once.
  const bar = page.getByRole("region", { name: /waiting for restart\.$/ });
  // This server can't restart itself: the bar saves every waiting change in one write and says when they apply.
  const saved = page.waitForResponse(
    (response) => new URL(response.url()).pathname === "/api/system/config/set-many" && response.ok(),
    { timeout: 15000 },
  );
  await bar.getByRole("button", { name: "Restart now", exact: true }).click();
  await saved;
  await page.getByText("Saved. It applies the next time Heinzel starts.").first().waitFor({ timeout: 15000 });
}

async function expectBound(expected) {
  await openConnectors();
  for (const [capability, adapter] of Object.entries(expected))
    if (SEVERAL.includes(capability)) assert.deepEqual(await switchedOn(capability), [NAMES[adapter]], capability);
    else assert.equal(await choice(capability).inputValue(), adapter, capability);
}

try {
  await openConnectors();
  // Nothing configured: the only installed chat adapter serves chat while nothing is configured, and the choice says so.
  assert.equal(await choice("chat").inputValue(), "");
  await page
    .getByRole("option", { name: "not set: Test serves it until you choose" })
    .first()
    .waitFor({ state: "attached" });

  const bridge = {
    mail: "bridge",
    calendar: "bridge",
    documents: "bridge-wiki",
    tracker: "bridge",
    chat: "bridge",
    meetings: "bridge",
    "code-host": "bridge",
    directory: "bridge",
  };
  for (const [capability, adapter] of Object.entries(bridge)) await bind(capability, adapter);
  await expectBound(bridge);
  if (shots) await page.screenshot({ path: `${shots}/connectors-${engine}.png`, fullPage: true });

  const switched = { mail: "other", calendar: "other", documents: "other", tracker: "other" };
  for (const [capability, adapter] of Object.entries(switched)) await bind(capability, adapter);
  await expectBound({ ...bridge, ...switched });

  const back = { mail: "bridge", documents: "bridge-docs" };
  for (const [capability, adapter] of Object.entries(back)) await bind(capability, adapter);
  const final = { ...bridge, ...switched, ...back };
  await expectBound(final);
  console.log(JSON.stringify({ ...final, documents: [final.documents], mail: [final.mail] }));
} catch (error) {
  if (shots) await page.screenshot({ path: `${shots}/connectors-${engine}-failed.png`, fullPage: true });
  throw error;
} finally {
  await browser.close();
}
