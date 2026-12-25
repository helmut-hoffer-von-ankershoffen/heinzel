// The Chrome sign-in import end to end against a real `hz ui` (ADR 0173): Settings > Browser, the dry run's sites,
// per-site ticks, Import, and Remove. The Mac app, which alone imports (ADR 0189), is a stand-in on the real bridge: it
// lists the sites of a made-up profile, says yes to its dialogs, answers names and keeps them in memory; no Chrome, no
// Keychain. The first question about lists gets a Cancel, and the next list is one that macOS blocked, as on a Mac where
// nobody has allowed Heinzel yet.
// Usage: BRIDGE_TOKEN=... LEDGER='{"site": [...]}' LISTED='{"sites": [...]}' node e2e/chrome-cookies.mjs URL SCREENSHOT_DIR
import assert from "node:assert/strict";
import { createHmac, randomBytes } from "node:crypto";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright-core";

const byCodeUnit = (a, b) => (a < b ? -1 : a > b ? 1 : 0); // a bare sort, spelled out: never locale order

const [url, shots] = process.argv.slice(2);
const token = process.env.BRIDGE_TOKEN;
const ledger = JSON.parse(process.env.LEDGER ?? "{}");
const listed = JSON.parse(process.env.LISTED ?? "{}");
const secrets = (process.env.SECRETS ?? "").split(",").filter(Boolean);
if (!url || !shots || !token) throw new Error("Usage: BRIDGE_TOKEN=... node e2e/chrome-cookies.mjs URL SCREENSHOT_DIR");
mkdirSync(shots, { recursive: true });
const origin = new URL(url).origin;

const kept = new Set();
const asked = [];
const frames = [];
const grant = "g".repeat(43);
const shown = "s".repeat(43); // the grant of a press on Show: only with it are there lists
let pressed = 0;
let allowed = false;
const list = (args, answer) => (args.grant === shown && pressed > 1 ? answer : { state: "ungranted" });
const answers = {
  cookies_probe: () => ({ imports: true, lists: true }),
  cookies_profiles: (args) =>
    list(args, allowed ? { state: "listed", profiles: [{ id: "Default", name: "Person" }] } : { state: "blocked" }),
  cookies_sites: (args) => list(args, listed),
  cookies_consent: (args) => {
    if (args.purpose === "list") {
      pressed += 1;
      return pressed > 1 ? { allowed: true, grant: shown } : { allowed: false };
    }
    asked.push(args);
    return { allowed: true, grant };
  },
  cookies_import: ({ sites }) => {
    const entries = sites.flatMap((site) => ledger[site] ?? []);
    for (const { url: at, name } of entries) kept.add(`${at}|${name}`);
    return {
      sites: sites.map((site) => ({ site, imported: (ledger[site] ?? []).length, skipped: 0 })),
      ledger: entries,
    };
  },
  cookies_ack: () => ({}),
  cookies_remove: ({ cookies }) => {
    for (const { url: at, name } of cookies) kept.delete(`${at}|${name}`);
    return { removed: cookies.length };
  },
  cookies_end: () => ({}),
};
// Neither side sends the token: each proves for this one connection that it knows it (`proof` in _browser_bridge.py).
const nonce = randomBytes(32).toString("base64url");
const proof = (side, theirs) =>
  createHmac("sha256", token)
    .update(["heinzel-cookie-bridge-v1", side, `127.0.0.1:${new URL(url).port}`, nonce, theirs].join("\n"))
    .digest("hex");
const socket = new WebSocket(`${origin.replace(/^http/, "ws")}/api/browser-bridge`, { headers: { Origin: origin } });
await new Promise((resolve, reject) => {
  const late = setTimeout(() => reject(new Error("The app's bridge did not connect.")), 15_000);
  socket.onopen = () => socket.send(JSON.stringify({ hello: "hz-browser-bridge", version: 1, nonce }));
  socket.onclose = ({ reason }) => reject(new Error(`The app's bridge was refused: ${reason}`));
  socket.onmessage = ({ data }) => {
    const frame = JSON.parse(data);
    if (frame.proof) {
      assert.equal(frame.proof, proof("hz", frame.nonce));
      socket.send(JSON.stringify({ proof: proof("app", frame.nonce) }));
      return;
    }
    if (frame.ready) {
      clearTimeout(late);
      resolve();
      return;
    }
    frames.push(data);
    socket.send(JSON.stringify({ id: frame.id, ok: true, result: answers[frame.command](frame.args) }));
  };
});

const browser = await chromium.launch({ headless: true });
const result = {};
try {
  const context = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 860 } });
  const page = await context.newPage();
  const bodies = [];
  const addresses = [];
  page.on("request", (request) => addresses.push(request.url()));
  page.on("response", async (response) => {
    if (new URL(response.url()).pathname.startsWith("/api/")) bodies.push(await response.text().catch(() => ""));
  });
  const address = new URL(url);
  await page.goto(`${address.origin}/?settings=browser${address.hash}`);
  const section = page.getByRole("region", { name: "Sign-ins from Chrome" });
  await section.getByText("No Chrome sign-ins imported").waitFor({ timeout: 20_000 });
  await page.reload();
  await section.getByRole("button", { name: "Import from Chrome…" }).waitFor({ timeout: 20_000 });
  // Opening the page, twice, has only asked whether the app is there: nothing has looked at Chrome.
  result.onLoad = [...new Set(frames.map((frame) => JSON.parse(frame).command))];
  await section.getByRole("button", { name: "Import from Chrome…" }).click();
  const dialog = page.getByRole("dialog", { name: "Import sign-ins from Chrome" });
  result.refused = await dialog.getByRole("alert").textContent();
  await dialog.getByRole("button", { name: "Try again" }).click();
  await dialog.getByRole("alert").getByText("System Settings").waitFor();
  result.blocked = await dialog.getByRole("alert").textContent();
  await page.screenshot({ path: join(shots, "chrome-import-blocked.png") });
  allowed = true;
  await dialog.getByRole("button", { name: "Try again" }).click();
  await dialog.getByText("example.org", { exact: true }).waitFor();
  const boxes = dialog.getByRole("checkbox");
  result.sites = await dialog.getByRole("listitem").allTextContents();
  result.tickedAtStart = (await Promise.all((await boxes.all()).map((box) => box.isChecked()))).filter(Boolean).length;
  await dialog.getByRole("button", { name: "Select all without a badge" }).click();
  await dialog.getByText("2 of 4 selected").waitFor();
  assert.equal(await dialog.getByRole("checkbox", { name: /google\.com/ }).isChecked(), false);
  assert.equal(await dialog.getByRole("checkbox", { name: /mybank\.de/ }).isChecked(), false);
  await page.screenshot({ path: join(shots, "chrome-import-dialog.png") });
  await dialog.getByRole("button", { name: "Import" }).click();
  await section
    .getByText("Imported 4 cookies for 2 sites")
    .waitFor({ timeout: 20_000 })
    .catch(async (error) => {
      const alert = [
        ...(await page.getByRole("alert").allTextContents()),
        await section.textContent(),
        await page.getByRole("dialog").allTextContents(),
      ];
      throw new Error(`Import did not finish: ${JSON.stringify(alert)}; ${error.message.split("\n")[0]}`);
    });
  await section.getByText("2 sites imported from Chrome").waitFor();
  await page.screenshot({ path: join(shots, "chrome-import-done.png") });
  const names = () => [...kept].map((entry) => entry.split("|")[1]).sort(byCodeUnit);
  result.stored = names();
  await section.getByRole("button", { name: "Remove example.org" }).click();
  await section.getByText("Removed the cookies imported for example.org from the built-in browser").waitFor();
  await section.getByText("1 site imported from Chrome").waitFor();
  result.afterRemove = names();
  result.asked = asked;
  result.pressed = pressed;
  result.addressed = addresses.filter((at) => at.includes(shown) || at.includes("grant"));
  const html = await page.content();
  result.leaked = secrets.filter(
    (secret) => html.includes(secret) || [...bodies, ...frames].some((body) => body.includes(secret)),
  );
  result.apiAnswers = bodies.length;
} finally {
  await browser.close();
  socket.close();
}
process.stdout.write(`${JSON.stringify(result)}\n`);
