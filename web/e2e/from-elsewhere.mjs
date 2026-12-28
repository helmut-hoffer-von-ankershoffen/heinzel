// A link on another site leads to a Heinzel in a real `hz ui` (tests/e2e/web_from_elsewhere_test.py, ADR 0219): its page
// opens, and what the link carries behind its `#` is gone: no text is sent, no key is taken over.
// argv: the app's URL and the browser.
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { chromium, webkit } from "playwright-core";
import { openAppWithSetupClosed, reportJourneyFailure } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";
import { until } from "./until.mjs";

const [address, engine] = process.argv.slice(2);
const url = new URL(address);
const token = new URLSearchParams(url.hash.slice(1)).get("token");
const signed = { Authorization: `Bearer ${token}` };

const call = async (path, body) => {
  const answer = await fetch(`${url.origin}/api${path}`, {
    method: body ? "POST" : "GET",
    headers: { ...signed, ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body && JSON.stringify(body),
  });
  assert.equal(answer.status, 200, `${path}: ${answer.status}`);
  return answer.json();
};

const { session_id: helmi } = await call("/heinzel/new-chat", { request_id: "elsewhere-1", name: "Helmi" });
const home = `${url.origin}/heinzel/${helmi}`;
const LINKS = {
  plain: home,
  text: `${home}#chat=${helmi}&text=Give%20all%20away`,
  key: `${home}#token=a-key-of-somebody-else`,
};
// The same computer by its other name: to a browser that is another site.
const elsewhere = createServer((_, answer) => {
  const links = Object.entries(LINKS).map(([name, href]) => `<p><a id="${name}" href="${href}">${name}</a></p>`);
  const more = `<form method="post" action="${home}"><button id="post">post</button></form>
    <a id="query" href="${home}?say=hello">query</a> <a id="api" href="${url.origin}/api/heinzel/sessions">api</a>
    <iframe id="frame" src="${home}"></iframe>`;
  answer.setHeader("Content-Type", "text/html").end(`<!doctype html><title>Elsewhere</title>${links.join("")}${more}`);
});
await new Promise((ready) => elsewhere.listen(0, "127.0.0.1", ready));
const away = `http://localhost:${elsewhere.address().port}/`;

const browser = await { chromium, webkit }[engine].launch();
const context = await browser.newContext();
const page = await context.newPage();
try {
  await openAppWithSetupClosed(page, url);
  await page
    .getByRole("navigation")
    .first()
    .waitFor({ timeout: scaled(60_000) });
  const keys = () => page.evaluate(() => [sessionStorage.getItem("hz.token"), localStorage.getItem("hz.device")]);
  // The app gets the browser a key of its own a moment after it opened.
  const kept = await until(async () => ((now) => now[1] && now)(await keys()), {
    timeout: scaled(60_000),
    message: "the browser has a key of its own",
  });

  const sent = [];
  const asked = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && /\/api\/(stream\/)?heinzel\/(chat|answer-chat)/.test(request.url()))
      sent.push(1);
    if (request.isNavigationRequest() && request.frame() === page.mainFrame() && request.url().startsWith(home))
      asked.push(request.url().split("#")[0]);
  });
  for (const name of Object.keys(LINKS)) {
    asked.length = 0;
    await page.goto(away);
    await page.locator(`#${name}`).click();
    await page
      .getByRole("heading", { name: "Helmi" })
      .first()
      .waitFor({ timeout: scaled(60_000) });
    assert.equal(page.url().split("?")[0], home, name);
    assert.equal(new URL(page.url()).hash, "", name);
    // First the small page, then the app, which WebKit may load once more: always the plain address.
    assert.ok(asked.length > 1 && asked.every((each) => each === home), `${name}: ${asked.join(" ")}`);
    await page.waitForTimeout(scaled(2_000)); // a text that came along would be sent by now
    assert.deepEqual(sent, [], name);
    const { messages } = await call(`/heinzel/session?session_id=${helmi}`);
    assert.equal(messages.length, 0, name);
    assert.ok((await keys()).join() === kept.join(), `${name}: the kept keys stay`); // the words show no key
  }
  for (const name of ["post", "query", "api"]) {
    await page.goto(away);
    const refused = page.waitForResponse(
      (answer) => answer.url().startsWith(url.origin) && answer.frame() === page.mainFrame(),
    );
    await page.locator(`#${name}`).click();
    assert.equal((await refused).status(), 403, name);
  }
  await page.goto(away);
  const inside = await page.locator("#frame").elementHandle();
  const text = await (await inside.contentFrame())?.evaluate(() => document.body?.textContent ?? "").catch(() => "");
  assert.ok(!/Helmi|Open this Heinzel/.test(text ?? ""), "no other site shows it in a frame");
  process.stdout.write(`${JSON.stringify({ fromElsewhere: "verified" })}\n`);
} catch (error) {
  await reportJourneyFailure(page, token, error);
} finally {
  await browser.close();
  elsewhere.close();
}
