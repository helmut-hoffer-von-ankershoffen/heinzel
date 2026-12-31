import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { fetchOnce } from "./fetch-once.mjs";

const [sessionUrl] = process.argv.slice(2);
if (!sessionUrl) throw new Error("Usage: node e2e/durable-composer.mjs SESSION_URL");

const firstSession = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const secondSession = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
const updateVersion = "0.7.31";
let restarted = false;
let updated = false;
const planToken = "durable-fixture-plan";
const updateRequests = { preview: 0, install: 0, restart: 0, lifecycle: 0, frontend: 0, verified: 0 };
const submissions = [];
const answerRequested = Promise.withResolvers();
const finishAnswer = Promise.withResolvers();
const autoFactsRequested = Promise.withResolvers();
const publishAutoFacts = Promise.withResolvers();

function sessionUrlFor(id) {
  const address = new URL(sessionUrl);
  address.pathname = "/heinzel";
  address.search = new URLSearchParams({ chat: id }).toString();
  return address.toString();
}

await page.route("**/api/update-status", (route) =>
  route.fulfill({
    json: {
      current: updated ? updateVersion : "0.7.30",
      latest: updateVersion,
      installed_at: "2026-10-28T12:00:00Z",
      available: !updated,
      supported: true,
      reason: null,
    },
  }),
);
await page.route("**/api/heinzel/session**", (route) => {
  const address = new URL(route.request().url());
  if (address.pathname !== "/api/heinzel/session") return route.continue();
  const id = address.searchParams.get("session_id");
  assert.ok(id === firstSession || id === secondSession, `unexpected session ${id}`);
  return route.fulfill({
    json: {
      session_id: id,
      name: id === firstSession ? "First helper" : "Second helper",
      schedule: null,
      messages: [],
    },
  });
});
await page.route("**/api/heinzel/chat", async (route) => {
  const body = route.request().postDataJSON();
  submissions.push(body);
  if (submissions.length === 1) return route.fulfill({ status: 503, json: { detail: "acknowledgement lost" } });
  return route.fulfill({
    json: { session_id: body.session_id, request_id: body.request_id, disposition: "queued", inbox_position: 1 },
  });
});
// The chat streams the answer (`POST /api/stream/heinzel/answer-chat`); its result is the plain call's answer.
await page.route(
  (url) => url.pathname === "/api/stream/heinzel/answer-chat",
  async (route) => {
    const body = route.request().postDataJSON();
    answerRequested.resolve(body);
    await finishAnswer.promise;
    const answer = {
      session_id: body.session_id,
      request_id: body.request_id,
      message: { id: "fixture-answer", seq: 3, role: "assistant", text: "The draft is ready.", status: "completed" },
    };
    return route.fulfill({
      contentType: "text/event-stream",
      body: `event: result\ndata: ${JSON.stringify({ data: answer })}\n\n`,
    });
  },
);
// The app streams the update (`POST /api/stream/system/update`) to show its steps; either route counts as an install.
const isUpdate = (url) => ["/api/system/update", "/api/stream/system/update"].includes(url.pathname);
await page.route(isUpdate, async (route) => {
  const event = (kind, data) => `event: ${kind}\ndata: ${JSON.stringify(data)}\n\n`;
  // The update button first reads the plan (`preview`), which installs nothing; only the agreed call installs.
  if (new URL(route.request().url()).searchParams.get("preview") === "true") {
    updateRequests.preview++;
    const plan = { current: "0.7.30", latest: updateVersion, core: "", plugins: [], desktop: false, token: planToken };
    const preview = {
      before: "0.7.30",
      after: "0.7.30",
      latest: updateVersion,
      updated: false,
      previewed: true,
      message: "This was a preview; nothing was changed.",
      next: ["hz system update --yes"],
      pinned_to: null,
      plugins: [],
      plan,
    };
    return route.fulfill({ contentType: "text/event-stream", body: event("result", { data: preview }) });
  }
  const agreed = new URL(route.request().url()).searchParams;
  assert.equal(agreed.get("yes"), "true", "An agreed update says so");
  assert.equal(agreed.get("plan"), planToken, "An agreed update names the plan that was shown");
  updateRequests.install++;
  updated = true;
  const result = {
    before: "0.7.30",
    after: updateVersion,
    latest: updateVersion,
    updated: true,
    message: "Isolated browser fixture update.",
    next: [],
    pinned_to: null,
    plugins: [],
    previewed: false,
  };
  return route.fulfill({
    contentType: "text/event-stream",
    body:
      event("phase", { id: "install", label: "Installing the update", state: "done" }) +
      event("result", { data: result }),
  });
});
await page.route("**/api/lifecycle", (route) => {
  updateRequests.lifecycle++;
  return route.fulfill({
    json: {
      instance: restarted ? "fixture-new-instance" : "fixture-old-instance",
      version: restarted ? updateVersion : "0.7.30",
      restartable: true,
    },
  });
});
await page.route("**/api/restart", (route) => {
  updateRequests.restart++;
  restarted = true;
  return route.fulfill({ json: { restarting: true, instance: "fixture-old-instance" } });
});
await page.route("**/api/lifecycle/verify", (route) => {
  updateRequests.verified++;
  return route.fulfill({
    json: { instance: "fixture-new-instance", version: updateVersion, matches: true, mismatched: [] },
  });
});
await page.route("**/api/frontend", async (route) => {
  updateRequests.frontend++;
  const response = await fetchOnce(route);
  const frontend = await response.json();
  return route.fulfill({ response, json: { ...frontend, version: updateVersion } });
});

try {
  await page.goto(sessionUrlFor(firstSession));
  await page.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
  const composer = page.getByLabel(/^Message /);
  await composer.waitFor();
  await composer.fill("First session draft survives the update");
  const firstKey = `hz.durable.composer.${firstSession}`;
  const secondKey = `hz.durable.composer.${secondSession}`;
  assert.match(await page.evaluate((key) => sessionStorage.getItem(key) ?? "", firstKey), /First session draft/);

  await page.goto(sessionUrlFor(secondSession));
  const secondComposer = page.getByLabel(/^Message /);
  await page.getByRole("button", { name: /^Second helper.*\. Switch Heinzel$/ }).waitFor();
  await secondComposer.waitFor();
  assert.equal(await secondComposer.inputValue(), "", "another durable session must not inherit the first draft");
  assert.equal(await page.evaluate((key) => sessionStorage.getItem(key), secondKey), null);

  const autoFacts = await page.evaluate(async () => {
    const response = await fetch("/api/auto-update", {
      headers: { Authorization: `Bearer ${sessionStorage.getItem("hz.token") ?? ""}` },
    });
    if (!response.ok) throw new Error("The isolated automatic-update facts were unavailable");
    return response.json();
  });
  const autoExplanation =
    "Automatic updates stay off in this isolated browser fixture while the manual update is verified.";
  await page.route("**/api/auto-update", async (route) => {
    autoFactsRequested.resolve();
    await publishAutoFacts.promise;
    return route.fulfill({ json: { ...autoFacts, held: autoExplanation, development: autoExplanation } });
  });
  // The version arrives last, as on a slow start: the footer's icons stand in their places without it. So do the parts
  // right of the update icon, each of which moves that icon and its pane. A pane that is not pressed goes with its icon,
  // so an answer between the look at the button's place and the press would fail the walk: all wait for the press.
  for (const late of ["system/info", "system/ui/status", "suggest/ready"])
    await page.route(`**/api/${late}`, async (route) => {
      await publishAutoFacts.promise;
      return route.fallback();
    });
  await page.goto(sessionUrlFor(firstSession));
  await page.getByLabel(/^Message /).waitFor();
  assert.equal(await page.getByLabel(/^Message /).inputValue(), "First session draft survives the update");
  assert.equal(await page.evaluate((key) => sessionStorage.getItem(key), secondKey), null);
  await page.getByRole("button", { name: `Heinzelmännchen ${updateVersion} is available` }).click();
  // The button names the version of the plan the pane read when it opened; the click sends that plan's token.
  const updateButton = page.getByRole("button", { name: `Update to ${updateVersion}`, exact: true });
  await updateButton.waitFor();
  await autoFactsRequested.promise;
  // Where a failure stood, in fixed words, and whether the button got the click: a press that hz lost and a press that
  // never ended look the same otherwise, for both end without a reload.
  let step = "";
  let clicks = 0;
  await page.exposeFunction("durableClicked", () => {
    clicks++;
  });
  try {
    const press = async () => {
      step = "pointing at the button";
      await updateButton.hover();
      const before = await updateButton.boundingBox();
      assert.ok(before);
      await page.mouse.move(before.x + before.width / 2, before.y + before.height / 2);
      await updateButton.evaluate((button, explanation) => {
        button.addEventListener("click", () => window.durableClicked());
        const geometry = () => {
          const { x, y, width, height } = button.getBoundingClientRect();
          return { x, y, width, height };
        };
        window.durableButtonGeometry = geometry;
        window.durablePressGeometry = null;
        const observer = new MutationObserver(() => {
          if (!document.body.textContent.includes(explanation)) return;
          observer.disconnect();
          const delivery = geometry();
          requestAnimationFrame(() => {
            const frame = geometry();
            requestAnimationFrame(() => {
              window.durablePressGeometry = { delivery, frame, settled: geometry() };
            });
          });
        });
        observer.observe(document.body, { subtree: true, childList: true, characterData: true });
      }, autoExplanation);
      step = "holding the button until the late facts are shown";
      await page.mouse.down();
      publishAutoFacts.resolve();
      await page.getByText(autoExplanation, { exact: true }).waitFor();
      await page.waitForFunction(() => window.durablePressGeometry !== null);
      // These are answers of their own. The footer makes room for them in a later frame, and its icons move.
      step = "holding the button until the footer shows its late parts";
      for (const part of ["@version", "@suggest"])
        await page.locator(`[data-footer-part="${part}"]:not([data-footer-hidden]) button`).waitFor();
      const frames = await page.evaluate(async () => {
        const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
        await frame();
        await frame();
        return { ...window.durablePressGeometry, footer: window.durableButtonGeometry() };
      });
      assert.equal(
        updateRequests.install,
        0,
        "Nothing may be installed before the click on the update button completes",
      );
      for (const [phase, bounds] of Object.entries(frames))
        assert.deepEqual(bounds, before, `Late facts must not move the pressed action during ${phase}`);
    };
    await press();
    // One click authorizes the plan, installs it and reloads after the verified restart. The time for the reload
    // counts from the release, so that a wait inside the press is never reported as a missing reload.
    step = "waiting for the reload after the release";
    await Promise.all([page.waitForEvent("load", { timeout: 30_000 }), page.mouse.up()]);
    assert.equal(clicks, 1, "The button that was pressed must get the click");
  } catch (error) {
    // Fixed facts only: never emit composer text, session storage contents, tokens or arbitrary server errors.
    const state = await page.evaluate(() => {
      const saved = sessionStorage.getItem("hz.update.receipt");
      let receipt = "absent";
      try {
        const stage = saved && JSON.parse(saved).stage;
        if (["uncertain", "installed", "reloading"].includes(stage)) receipt = stage;
        else if (saved) receipt = "invalid";
      } catch {
        receipt = "invalid";
      }
      return {
        receipt,
        modal: !!document.querySelector('[role="dialog"],[role="alertdialog"]'),
        terminal: !!document.querySelector(".xterm"),
        preservationBlocked: document.body.textContent.includes(
          "Close the terminal or editor before updating; its open work will stay here.",
        ),
      };
    });
    const composer = (await page.getByLabel(/^Message /).count()) > 0;
    console.error(
      `DURABLE_UPDATE_STATE:${JSON.stringify({ step, clicks, ...state, composer, updated, restarted, requests: updateRequests })}`,
    );
    throw error;
  }
  await page.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
  await page.waitForFunction(() => sessionStorage.getItem("hz.update.receipt") === null, null, { timeout: 15_000 });
  assert.equal(updateRequests.preview, 1, "The pane reads one plan, and the click installs that one unread again");
  assert.equal(updateRequests.install, 1, "One click on the update button must install exactly once");
  assert.equal(updateRequests.restart, 1, "One physical gesture must restart exactly once");
  assert.equal(await page.getByLabel(/^Message /).inputValue(), "First session draft survives the update");

  await page.goto(sessionUrlFor(secondSession));
  await page.getByLabel(/^Message /).waitFor();
  assert.equal(await page.getByLabel(/^Message /).inputValue(), "");
  await page.goto(sessionUrlFor(firstSession));
  await page.getByLabel(/^Message /).waitFor();
  await page.getByRole("button", { name: "Send" }).click();
  // A message that did not go through waits in its bubble with "Try again" under it (ADR 0157, board 7).
  const tryAgain = page.locator("[data-message-state]").getByRole("button", { name: "Try again" });
  await tryAgain.waitFor();
  // Each message has an entry of its own beside the text (`keptMessages.ts`).
  const keptMessage = async () => {
    const found = await page.evaluate(
      (start) => Object.keys(sessionStorage).flatMap((key) => (key.startsWith(start) ? [sessionStorage[key]] : [])),
      `${firstKey}/`,
    );
    assert.equal(found.length, 1, "one message is kept, once");
    const { place, request } = JSON.parse(found[0]);
    return { [place]: request };
  };
  const savedPending = await keptMessage();
  assert.equal(savedPending.pending.message, "First session draft survives the update");
  const requestId = savedPending.pending.request_id;
  await page.reload();
  await page.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
  await tryAgain.waitFor();
  const savedAfterReload = await keptMessage();
  assert.equal(savedAfterReload.pending.request_id, requestId);
  await page
    .locator('[data-message-speaker="you"]')
    .filter({ hasText: "First session draft survives the update" })
    .waitFor();
  assert.equal(await page.getByLabel(/^Message /).inputValue(), "", "the waiting message is in its bubble, not twice");
  const retryResponse = page.waitForResponse(
    (response) => new URL(response.url()).pathname === "/api/heinzel/chat" && response.status() === 200,
  );
  await tryAgain.click();
  await retryResponse;
  assert.equal(submissions.length, 2);
  assert.deepEqual(submissions[1], submissions[0], "retry after reload must use the exact same session and request id");
  assert.equal(submissions[0].session_id, firstSession);
  assert.equal(submissions[0].request_id, requestId);
  assert.deepEqual(await answerRequested.promise, { session_id: firstSession, request_id: requestId });
  const acceptedPending = await keptMessage();
  assert.equal(acceptedPending.pending.accepted, true, "acceptance alone must preserve a still-unanswered message");
  assert.equal(acceptedPending.pending.request_id, requestId);
  finishAnswer.resolve();
  const left = (start) => Object.keys(sessionStorage).filter((key) => key.startsWith(start));
  await page.waitForFunction((start) => !Object.keys(sessionStorage).some((key) => key.startsWith(start)), firstKey);
  assert.deepEqual(await page.evaluate(left, firstKey), []);

  await page.goto(sessionUrlFor(secondSession));
  await page.getByLabel(/^Message /).waitFor();
  assert.equal(await page.getByLabel(/^Message /).inputValue(), "");
  console.log(
    JSON.stringify({
      updateReload: "verified",
      firstSession,
      secondSession,
      requestId,
      submissions: submissions.length,
    }),
  );
} finally {
  finishAnswer.resolve();
  publishAutoFacts.resolve();
  await page.unrouteAll({ behavior: "wait" });
  await context.close();
  await browser.close();
}
