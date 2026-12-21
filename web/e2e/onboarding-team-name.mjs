// Fresh first-run setup: enter a full team name and a short label, reload, and see both again.
import assert from "node:assert/strict";
import { chromium, webkit } from "playwright-core";
import { until } from "./until.mjs";

const url = new URL(process.argv[2]);
url.pathname = "/doctor";
const [, , , engine, viewport] = process.argv;
const size = viewport === "phone" ? { width: 390, height: 844 } : { width: 1280, height: 900 };
const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
const context = await browser.newContext({ serviceWorkers: "block", viewport: size });
const page = await context.newPage();
// Bead 01wna: record a cheap timeline; it is printed only when the backend profile wait fails.
const diag = [];
const t0 = Date.now();
const note = (line) => diag.push(`${Date.now() - t0}ms ${line}`);
page.on("request", (r) => {
  const u = new URL(r.url());
  if (u.pathname.startsWith("/api/system/config"))
    note(`req ${u.searchParams.get("key")}=${u.searchParams.get("value")}`);
});
page.on("response", (r) => {
  const u = new URL(r.url());
  if (u.pathname.startsWith("/api/system/config") || u.pathname === "/api/org/show")
    note(`res ${u.pathname} ${u.searchParams.get("key") ?? ""} ${r.status()}`);
});
page.on("console", (m) => note(`console ${m.type()} ${m.text().slice(0, 200)}`));
await context.exposeFunction("hzDiag", (line) => note(`page ${line}`));
await context.addInitScript(() => {
  const report = (line) => window.hzDiag?.(line);
  for (const type of ["focusin", "focusout", "keydown", "change", "pointerdown", "pointerup", "click"])
    document.addEventListener(
      type,
      (e) =>
        report(
          `${type} ${e.target?.tagName}#${e.target?.getAttribute?.("aria-label") ?? e.target?.id ?? ""} ${e.key ?? ""} active=${document.activeElement?.tagName} inert=${document.getElementById("root")?.hasAttribute("inert")}`,
        ),
      true,
    );
  new MutationObserver((ms) => {
    for (const m of ms) report(`attr ${m.target.id} ${m.attributeName}=${m.target.getAttribute(m.attributeName)}`);
  }).observe(document, { subtree: true, attributes: true, attributeFilter: ["inert", "hidden", "data-leaving"] });
});

// Until the first profile read answers, the wizard shows "Who you are" whatever step it saved; it then jumps to that
// step. Wait for the read (started before the reload) and let the saved step show, or Next would skip past Team.
async function toTeamStep(read = Promise.resolve()) {
  await page.locator("#splash").waitFor({ state: "hidden", timeout: 30000 });
  const wizard = page.getByRole("dialog", { name: "Set up hz" });
  await wizard.waitFor({ timeout: 15000 });
  await read;
  const team = wizard.getByRole("heading", { name: "Your team" });
  await team.waitFor({ timeout: 3000 }).catch(() => undefined);
  // The Team step follows "Who you are"; after a reload the wizard comes back to the step it left.
  if (!(await team.isVisible())) await wizard.getByRole("button", { name: "Next" }).click();
  await wizard.getByRole("heading", { name: "Your team" }).waitFor();
  return wizard;
}

try {
  await page.goto(url.href);
  const setup = page.getByRole("dialog", { name: "Set up hz" });
  await setup.getByLabel("Handle", { exact: true }).fill("mira");
  // On the phone Enter leaves the field. On the desktop the press on the time zone button does, as a person's: the
  // handle's save must not move the button before the release, or the click and the time zone are lost.
  if (viewport === "phone") await setup.getByLabel("Handle", { exact: true }).press("Enter");
  await setup.getByLabel("Role", { exact: true }).selectOption("engineer");
  await setup.getByRole("button", { name: /Use this browser's/ }).click({ delay: 80 });
  await setup.getByRole("button", { name: "Next", exact: true }).waitFor();
  // Read the genuine backend after the UI's writes; never report the session credential.
  const token = new URLSearchParams(url.hash.slice(1)).get("token");
  await until(
    () =>
      page.evaluate(async (token) => {
        const response = await fetch("/api/org/show", { headers: { Authorization: `Bearer ${token}` } });
        if (!response.ok) return false;
        const profile = await response.json();
        return profile.handle === "mira" && profile.role === "engineer" && !!profile.timezone && profile.complete;
      }, token),
    { message: "the backend never recorded the profile the wizard saved" },
  ).catch(async (error) => {
    const profile = await page
      .evaluate(
        async (token) => (await fetch("/api/org/show", { headers: { Authorization: `Bearer ${token}` } })).text(),
        token,
      )
      .catch(String);
    note(`profile ${profile.slice(0, 400)}`);
    console.error(
      `onboarding timeline (bead 01wna, see the lines after this one in this job log):\n${diag.join("\n")}`,
    );
    error.message +=
      ' [timeline and backend profile printed to stderr above, search "onboarding timeline (bead 01wna"]';
    throw error;
  });
  let wizard = await toTeamStep();
  const field = wizard.getByLabel("Team name");
  assert.equal(await field.inputValue(), "");
  await field.fill("Design Systems");
  const short = wizard.getByLabel("Team short name");
  assert.equal(await short.getAttribute("placeholder"), "DS");
  await field.press("Enter");
  await wizard.getByText("Saved").first().waitFor();
  await short.fill("Studio");
  await short.press("Enter");
  await wizard.getByText("Saved").nth(1).waitFor();
  if (viewport === "phone") {
    const fontSize = await short.evaluate((element) => Number.parseFloat(getComputedStyle(element).fontSize));
    assert.ok(fontSize >= 16);
  }
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);

  const read = page.waitForResponse((response) => new URL(response.url()).pathname === "/api/org/show");
  await page.reload();
  wizard = await toTeamStep(read);
  assert.equal(await wizard.getByLabel("Team name").inputValue(), "Design Systems");
  assert.equal(await wizard.getByLabel("Team short name").inputValue(), "Studio");
  await wizard.getByRole("button", { name: "Back", exact: true }).click();
  assert.equal(await wizard.getByLabel("Handle", { exact: true }).inputValue(), "mira");
  assert.equal(await wizard.getByLabel("Role", { exact: true }).inputValue(), "engineer");
  assert.equal(await wizard.getByRole("button", { name: "Next", exact: true }).isEnabled(), true);

  await wizard.getByRole("button", { name: "Close setup" }).click();
  await page.goto(new URL("/profile?settings=team", url).href);
  const settings = page.getByRole("dialog", { name: "Settings" });
  assert.equal(await settings.getByLabel("Team short name").inputValue(), "Studio");
  await settings.getByRole("button", { name: "Close settings" }).click();
  await page.getByRole("button", { name: "Edit Team, currently Design Systems", exact: true }).waitFor();
  console.log(JSON.stringify({ team: "Design Systems", short: "Studio" }));
} finally {
  await browser.close();
}
