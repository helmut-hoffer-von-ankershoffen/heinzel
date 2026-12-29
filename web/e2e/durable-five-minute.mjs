import { chromium, webkit } from "playwright-core";
import { openAppWithSetupClosed, openCheckIn, openDetails, openRetire, pressOnCard, toPage } from "./chat-ready.mjs";
import { fetchOnce } from "./fetch-once.mjs";

const supplied = process.argv[2];
if (!supplied) throw new Error("Missing isolated web URL");
const browser = await (process.argv[3] === "webkit" ? webkit : chromium).launch({ headless: true });
const context = await browser.newContext({
  serviceWorkers: "block",
  viewport: { width: 390, height: 844 },
  isMobile: true,
  hasTouch: true,
});
const page = await context.newPage();
const token = new URL(supplied).hash.match(/(?:^#|&)token=([^&]+)/)?.[1];

try {
  const target = new URL(supplied);
  target.pathname = "/heinzel";
  target.searchParams.set("create", "1");
  // Setup closes only after the profile answered and the splash left (chat-ready.mjs); a known person starts it.
  await openAppWithSetupClosed(page, target);
  // One box and nothing to choose first: nobody is created until the first message is sent.
  const first = page.locator("main").getByRole("textbox", { name: "What should Helmi do for you?" });
  await first.waitFor();
  const send = page.locator("main").getByRole("button", { name: "Send", exact: true });
  if (!(await send.isDisabled())) throw new Error("An empty message could be sent");
  const listed = await page.evaluate(async () => {
    const response = await fetch("/api/heinzel/sessions", {
      headers: { Authorization: `Bearer ${sessionStorage.getItem("hz.token")}` },
    });
    return (await response.json()).sessions.length;
  });
  if (listed !== 0) throw new Error("Opening the box created a Heinzel");
  await first.fill("Say hello.");
  const creation = page.waitForResponse((response) => new URL(response.url()).pathname === "/api/heinzel/new-chat");
  await send.click();
  const selected = (await (await creation).json()).session_id;
  if (!selected) throw new Error("The created profile was not selected");
  // Sending lands in the new Heinzel's conversation, which shows the look hz picked.
  await page.waitForURL((url) => url.searchParams.get("chat") === selected);
  await page.getByLabel(/^Message /).waitFor();
  const header = page
    .getByRole("complementary", { name: "Chat" })
    .getByRole("button", { name: "Customize Helmi" })
    .locator('svg[data-view="bust"]');
  await header.waitFor();
  // Back on the page it stands in the list, and its own page renames it.
  await toPage(page);
  await page
    .getByRole("region", { name: "Your Heinzels" })
    .getByRole("link", { name: /^Helmi/ })
    .click();
  await page.waitForURL((url) => url.pathname === `/heinzel/${selected}`);
  const own = page.locator("main");
  await own.getByRole("button", { name: "Change the name" }).click();
  const name = own.getByLabel("Name", { exact: true });
  await name.waitFor();
  let saves = 0;
  await page.route("**/api/heinzel/profile", async (route) => {
    saves += 1;
    const actual = await fetchOnce(route);
    if (!actual.ok()) throw new Error(`The isolated profile save failed: ${actual.status()}`);
    await route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: "lost acknowledgement" }),
    });
  });
  // Whether the page ever said that it was not saved, however shortly.
  await own.evaluate((main) => {
    window.alerts = [];
    const look = () =>
      window.alerts.push(...[...main.querySelectorAll('[role="alert"]')].map((one) => one.textContent));
    new MutationObserver(look).observe(main, { childList: true, subtree: true, characterData: true });
  });
  await name.fill("Mobile helper");
  await own.getByRole("button", { name: "Save", exact: true }).click();
  // hz had saved it although its answer was lost, and tells so by itself: the page says "Saved", never "Not saved".
  await own.getByRole("status").getByText("Saved", { exact: true }).waitFor();
  await own.getByRole("heading", { name: "Mobile helper", exact: true }).waitFor();
  const wrong = await page.evaluate(() => window.alerts);
  if (wrong.length > 0) throw new Error(`A name that was saved was called: ${wrong.join(" ")}`);
  await page.reload();
  await page.locator("#splash").waitFor({ state: "hidden", timeout: 30000 });
  // The reloaded page shows the new name, with nothing left to save.
  await own.getByRole("heading", { level: 1, name: "Inside Mobile helper" }).waitFor();
  if (saves !== 1 || (await name.count()) > 0)
    throw new Error("Reload did not show the committed profile without another save");
  await page.unroute("**/api/heinzel/profile");
  // One that hz never got is called not saved, and the name that stands is shown again.
  await page.route("**/api/heinzel/profile", (route) => route.fulfill({ status: 503, json: { detail: "hz is away" } }));
  await own.getByRole("button", { name: "Change the name" }).click();
  await name.fill("Never saved");
  await own.getByRole("button", { name: "Save", exact: true }).click();
  await own
    .getByRole("alert")
    .getByText(/^Not saved\./)
    .waitFor();
  await own.getByRole("heading", { level: 2, name: "Mobile helper", exact: true }).waitFor();
  await page.unroute("**/api/heinzel/profile");
  // Its conversation opens from the list of all of them, beside the page (on a phone in the Chat tab).
  await page.goto(new URL(`/heinzel?chat=${selected}`, target).href);
  await page.locator("#splash").waitFor({ state: "hidden", timeout: 30000 });
  const composer = page.getByLabel(/^Message /);
  const chatTab = page.getByRole("tab", { name: "Chat", exact: true });
  await composer.or(chatTab).first().waitFor();
  if (!(await composer.isVisible())) await chatTab.click();
  await composer.waitFor();
  const readSchedule = async () =>
    await page.evaluate(async (expected) => {
      const session = new URLSearchParams(location.search).get("chat");
      if (session !== expected) throw new Error("The selected personal conversation changed");
      const credential = sessionStorage.getItem("hz.token");
      const response = await fetch(`/api/heinzel/session?session_id=${encodeURIComponent(session ?? "")}`, {
        headers: { Authorization: `Bearer ${credential}` },
      });
      if (!response.ok) throw new Error(`Isolated schedule read failed: ${response.status}`);
      const snapshot = await response.json();
      if (snapshot.session_id !== expected) throw new Error("The schedule belongs to another personal conversation");
      return snapshot;
    }, selected);
  const beforeProposal = await readSchedule();
  if (beforeProposal.schedule !== null) throw new Error("An unverified runner changed the schedule");
  if (await page.getByRole("button", { name: "Do it", exact: true }).count())
    throw new Error("An unverified runner produced an approval action");

  // A new check-in begins inside the Heinzel, under "Customize"; once there is one, its card stands in the chat.
  await openCheckIn(page);
  await page.getByRole("button", { name: "Propose check-in schedule" }).click();
  await page.getByText("proposed", { exact: true }).waitFor();
  const inactive = await readSchedule();
  if (inactive.schedule?.status !== "proposed")
    throw new Error("Explicit proposal did not leave the schedule inactive");
  await page.getByRole("button", { name: "Review activation in chat" }).click();
  await page.getByRole("button", { name: "Do it" }).first().waitFor();
  const beforeActivationApproval = await readSchedule();
  if (beforeActivationApproval.schedule?.status !== "proposed") throw new Error("Schedule activated before review");
  await pressOnCard(page.getByRole("button", { name: "Do it" }).first());
  await page.getByText("active", { exact: true }).waitFor();
  const active = await readSchedule();
  if (active.schedule?.status !== "active") throw new Error("Human confirmation did not activate schedule");
  // Pause and resume live inside the Heinzel, under "Customize": pause at once; Undo opens the resume to confirm as one whole item.
  await openDetails(page, { show: "page" });
  const { checkIn: lifecycle } = await openRetire(page);
  await lifecycle.getByRole("button", { name: "Pause" }).click();
  await lifecycle.getByText(/check-in is paused\. /).waitFor();
  const paused = await readSchedule();
  if (paused.schedule?.status !== "paused" || paused.schedule.revision !== active.schedule.revision + 1)
    throw new Error("Pause did not update the reviewed schedule exactly once");
  await lifecycle.getByRole("button", { name: "Undo" }).click();
  const resume = page.getByRole("alertdialog", { name: /^Resume / });
  await resume.getByRole("button", { name: /^Resume / }).click();
  await resume.waitFor({ state: "hidden" });
  await lifecycle.getByText(/ looks in on this chat every so often\.$/).waitFor();
  const resumed = await readSchedule();
  if (resumed.schedule?.status !== "active" || resumed.schedule.revision !== paused.schedule.revision + 1)
    throw new Error("Resume did not update the reviewed schedule exactly once");
  if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth))
    throw new Error("The mobile page overflows horizontally");
  console.log(JSON.stringify({ browser: "approved", session: active.session_id }));
} catch (error) {
  const message = error instanceof Error ? (error.stack ?? error.message) : String(error);
  const visible = await page
    .locator("body")
    .innerText()
    .catch(() => "");
  process.stderr.write(
    `${message}\n${visible}`.replaceAll(decodeURIComponent(token ?? ""), "<redacted-session>") + "\n",
  );
  process.exitCode = 1;
} finally {
  await context.close();
  await browser.close();
}
