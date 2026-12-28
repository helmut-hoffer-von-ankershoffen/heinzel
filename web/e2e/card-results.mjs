// What came of a card stands under the answer that asked, against a real hz: in the window where it was pressed, in a
// second one, on a phone and after a reload; it says when it was undone or changed again since. And a press that did not
// reach hz is said after a reload (F1, F2, F5, F48, F49).
// argv: the app's URL, the Heinzel's id, the engine. HZ_CARDS_PICTURES: a folder for pictures.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium, webkit } from "playwright-core";
import { openAppWithSetupClosed } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const [link, session, engine = "chromium"] = process.argv.slice(2);
const hz = new URL(link);
const token = decodeURIComponent(/(?:^#|&)token=([^&]+)/.exec(hz.hash)?.[1] ?? "");
const pictures = process.env.HZ_CARDS_PICTURES;
if (pictures) mkdirSync(pictures, { recursive: true });

const ask = async (path, body) => {
  const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
  const sent = body && { method: "POST", body: JSON.stringify({ session_id: session, ...body }) };
  const answer = await fetch(`${hz.origin}/api/heinzel/${path}`, { headers, ...sent });
  assert.equal(answer.status, 200, path);
  return answer.json();
};
/** Somebody else changes it: the CLI, another device. */
async function wears(hat) {
  const { profile_revision: expected_revision, name, appearance } = await ask(`session?session_id=${session}`);
  await ask("profile", {
    ...{ request_id: crypto.randomUUID(), expected_revision, name },
    appearance: { ...appearance, hat },
  });
}

const browser = await { chromium, webkit }[engine].launch({ headless: true });
const errors = [];
const open = async (context, path) => {
  const page = await context.newPage();
  page.setDefaultTimeout(scaled(20_000));
  page.on("pageerror", (error) => errors.push(String(error)));
  const url = new URL(link);
  [url.pathname, url.search] = path.split("?");
  await openAppWithSetupClosed(page, url);
  return page;
};
const chat = (page) => page.getByRole("complementary", { name: "Chat" });
/** The result, under the answer that asked; no window says it twice. */
const says = async (page, words, hat) => {
  await chat(page).getByText(words, { exact: true }).waitFor();
  assert.equal(await page.getByText(words, { exact: true }).count(), 1, words);
  const after = await chat(page).evaluate((all, text) => {
    const [answer, result] = ["One press, please.", text].map((one) =>
      [...all.querySelectorAll("p, div")].findLast((each) => each.textContent.trim() === one),
    );
    return answer.compareDocumentPosition(result) === Node.DOCUMENT_POSITION_FOLLOWING;
  }, words);
  assert.ok(after, `“${words}” stands below its answer`);
  const face = chat(page).locator("[data-came-of] svg[data-view]");
  await page.waitForFunction(
    ([one, colour]) => one.getAttribute("data-hat") === colour,
    [await face.elementHandle(), hat],
  );
};
const step = async (name, pages) => {
  if (!pictures) return;
  for (const [where, page] of Object.entries(pages))
    await page.screenshot({ path: `${pictures}/${name}-${where}-${engine}.png` });
};

try {
  const desk = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 900 } });
  const small = await browser.newContext({
    ...{ serviceWorkers: "block", viewport: { width: 390, height: 844 }, hasTouch: true },
    ...(engine === "chromium" && { isMobile: true }),
  });
  const mine = await open(desk, `/heinzel/${session}?chat=${session}`);
  const other = await open(desk, `/?chat=${session}`);
  const phone = await open(small, `/?chat=${session}`);
  const all = { mine, other, phone };
  const yes = (page) => chat(page).getByRole("button", { name: "Change Helmi", exact: true });
  for (const page of Object.values(all)) await yes(page).waitFor();
  await step("0-asks", all);

  // hz is away for the press: the card stays and says so, and after the reload it still does.
  await mine.route("**/heinzel/answer-ask", (route) => route.abort());
  await yes(mine).click();
  await chat(mine).getByRole("alert").waitFor();
  await mine.unroute("**/heinzel/answer-ask");
  await mine.reload();
  await chat(mine).getByText("Your press did not reach hz. Nothing was changed yet.").waitFor();
  await step("1-lost", { mine });

  await mine.waitForTimeout(1_000); // a card that has just come takes no press for a moment (`useSteadyCards`)
  await yes(mine).click();
  for (const page of Object.values(all)) {
    await says(page, "Saved: a blue hat.", "blue");
    assert.equal(
      await page.getByRole("button", { name: "Change Helmi", exact: true }).count(),
      0,
      "nobody asks any more",
    );
  }
  assert.equal(await chat(mine).getByText("did not reach hz", { exact: false }).count(), 0);
  await step("2-saved", all);
  for (const page of [mine, phone]) {
    await page.reload();
    await says(page, "Saved: a blue hat.", "blue");
  }
  await step("3-reloaded", { mine, phone });

  await chat(other).getByRole("button", { name: /^Undo/ }).first().click();
  for (const page of Object.values(all)) await says(page, "Undone: a green hat again.", "green");
  await step("4-undone", all);

  await wears("red");
  for (const page of Object.values(all)) await says(page, "It was a blue hat. Changed again since.", "red");
  assert.equal(await chat(mine).locator("[data-came-of]").getByRole("button", { name: /^Undo/ }).count(), 0);
  await step("5-changed-since", all);
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ engine, completed: true }));
} catch (error) {
  process.stderr.write(`${String(error?.stack ?? error).replaceAll(token, "<redacted-session>")}\n`);
  process.exitCode = 1;
} finally {
  await browser.close();
}
