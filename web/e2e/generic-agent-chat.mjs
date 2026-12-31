import assert from "node:assert/strict";
import { rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import {
  createHeinzelWith,
  openAppWithSetupClosed,
  openChatJourney,
  openDetails,
  openRecords,
  openStepsTaken,
  pageHasGrown,
  pressOnCard,
  recurringTurns,
  revealChat,
  toChat,
} from "./chat-ready.mjs";
import { disclosureDiagnostics, watchDisclosure } from "./disclosure-diagnostics.mjs";
import { scrollSettled } from "./settle.mjs";

const { browser, context, page, token, url } = await openChatJourney();
const latePage = process.argv[4] === "late-page";
let replyDisclosureTrace = [];
if (latePage) {
  // Commit page DOM growth between press/release, while its resize
  // notification arrives after release. Keep actual browser layout, response data and physical pointer events.
  await page.addInitScript(() => {
    const NativeObserver = window.ResizeObserver;
    const pending = new Map();
    window.__hzHoldPageResize = false;
    window.__hzReleasePageResize = () => {
      window.__hzHoldPageResize = false;
      for (const [observer, deliver] of pending) {
        pending.delete(observer);
        deliver();
      }
    };
    window.ResizeObserver = class extends NativeObserver {
      constructor(callback) {
        super((entries, observer) => {
          if (window.__hzHoldPageResize && entries.some(({ target }) => target.querySelector("#content")))
            pending.set(observer, () => callback(entries, observer));
          else callback(entries, observer);
        });
      }
      disconnect() {
        pending.delete(this);
        super.disconnect();
      }
    };
  });
}
const trace = [];
const began = Date.now();
const watched = new Set([
  "/api/heinzel/new-chat", // bead f67s: the first start's Start must show whether it answered
  "/api/heinzel/chat",
  "/api/stream/heinzel/answer-chat",
  "/api/heinzel/chat-turn-state",
  "/api/heinzel/abandon-chat-turn",
  "/api/heinzel/session",
]);
page.on("response", (response) => {
  const request = response.request();
  const path = new URL(response.url()).pathname;
  if (watched.has(path)) trace.push(`+${Date.now() - began}ms ${request.method()} ${path} ${response.status()}`);
});
page.on("request", (request) => {
  const path = new URL(request.url()).pathname;
  if (watched.has(path)) trace.push(`+${Date.now() - began}ms ${request.method()} ${path} sent`);
});
page.on("requestfailed", (request) => {
  const path = new URL(request.url()).pathname;
  if (watched.has(path)) trace.push(`${request.method()} ${path} failed`);
});
try {
  await openAppWithSetupClosed(page, url);
  const text = "Prepare a private draft and suggest an identity.";
  await createHeinzelWith(page, text);
  trace.push(`+${Date.now() - began}ms create pressed`);
  const message = page.getByLabel(/^Message /);
  await message.waitFor();
  assert.equal(await message.inputValue(), text);
  await page.getByRole("button", { name: "Send" }).click();
  await page.getByText("I prepared proposals for your review.").waitFor({ timeout: 30000 });
  await openStepsTaken(page);
  const replyActivity = page.getByText("Tool activity for this reply · 4 events");
  await watchDisclosure(replyActivity, "reply-activity");
  const fractionalScroll = process.argv[6] === "fractional";
  const partialScroll = process.argv[6] === "partial";
  const workspaceScroll = fractionalScroll || partialScroll || process.argv[6] === "smooth";
  // The chat of a phone has the whole screen and never moves with the workspace. The panels that still stand below the
  // page do: there the same press lands on the calendar's own button while the scroll is under way.
  let pressed = replyActivity;
  if (workspaceScroll) {
    await openDetails(page, { show: "page" });
    await openRecords(page);
    await page.getByRole("button", { name: "Open calendar", exact: true }).first().click();
    pressed = page.getByRole("tabpanel", { name: "Calendar" }).getByRole("button", { name: "Close calendar" });
    await scrollSettled(pressed, { scrollend: false });
  }
  if (fractionalScroll || partialScroll) {
    const clipping = partialScroll ? 5 : 0.25;
    // Queue native animation at the exact fractional or partially clipped press.
    // The separate smooth cases retain their already-running-at-down pressure.
    await pressed.hover();
    await pressed.evaluate((node, clipping) => {
      const scroller = node.closest(".workspace-scroll");
      const contentBottom = () => scroller.getBoundingClientRect().top + scroller.clientTop + scroller.clientHeight;
      const desiredBottom = contentBottom() + clipping;
      scroller.scrollTo({
        top: scroller.scrollTop - (desiredBottom - node.getBoundingClientRect().bottom),
        behavior: "instant",
      });
      node.style.translate = `0 ${desiredBottom - node.getBoundingClientRect().bottom}px`;
      window.addEventListener(
        "pointerdown",
        (event) => {
          const origin = scroller.scrollTop;
          const rect = node.getBoundingClientRect();
          const press = {
            trusted: event.isTrusted,
            primary: event.isPrimary && event.button === 0,
            control: node.contains(event.target) && node.tagName === "BUTTON",
            target:
              event.target instanceof Element ? `${event.target.tagName} ${event.target.textContent.slice(0, 60)}` : "",
            clipping: rect.bottom - contentBottom(),
            origin,
            destination: origin - 120,
            documentObserved: false,
          };
          window.__hzFractionalPress = press;
          // Window capture precedes the product's document capture handler. Observe
          // propagation without intercepting it; both listeners remove themselves.
          document.addEventListener(
            "pointerdown",
            () => {
              press.documentObserved = true;
            },
            { capture: true, passive: true, once: true },
          );
          scroller.scrollTo({ top: press.destination, behavior: "smooth" });
        },
        { capture: true, passive: true, once: true },
      );
    }, clipping);
    // WebKit applies programmatic overflow scrolls and the translate in a later rendering update, and the hover
    // above can still settle: measure only after two frames, then check the summary is what the pointer hits.
    const frames = () =>
      page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await frames();
    const point = await pressed.boundingBox();
    assert.ok(point);
    const at = { x: point.x + point.width / 2, y: point.y + point.height / 2 };
    await page.mouse.move(at.x, at.y);
    await frames();
    const hit = await pressed.evaluate((node, { x, y }) => {
      const found = document.elementFromPoint(x, y);
      return node.contains(found) ? "" : `${found?.tagName} ${found?.textContent?.slice(0, 60)}`;
    }, at);
    assert.equal(hit, "", "the press point must hit the button before the press");
    await page.mouse.down();
    const press = await page.evaluate(() => window.__hzFractionalPress);
    assert.equal(press?.trusted, true, "fractional pressure must originate from a trusted physical press");
    assert.equal(press.primary, true, "fractional pressure must use the primary pointer and button");
    assert.equal(press.control, true, `fractional pressure must press the calendar's own button, not ${press.target}`);
    assert.equal(press.clipping, clipping, "the pressed control must meet the exact requested workspace clipping");
    assert.ok(press.origin > 120, "the controlled press must have real workspace scroll distance");
    assert.equal(press.origin - press.destination, 120);
    assert.equal(press.documentObserved, true, "the queued native request must precede document capture");
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    // Keep the same native hold and release as the already-running pressure cases.
    await new Promise((resolve) => setTimeout(resolve, 250));
    await page.mouse.up();
  } else if (process.argv[6] === "smooth") {
    // Use the actual button with a swept hit area: its fixed pointer point
    // stays inside throughout 120px of native travel, including before the press.
    // Strict held-position checks below keep that larger area from hiding drift.
    await pressed.evaluate((node) => {
      node.style.minHeight = "160px";
    });
    await pressed.hover();
    const box = await pressed.boundingBox();
    assert.ok(box);
    const point = { x: box.x + box.width / 2, y: box.y + box.height - 10 };
    await page.mouse.move(point.x, point.y);
    await page.exposeFunction("__hzPressOnSmoothScroll", () => page.mouse.down());
    const setupDeadline = performance.now() + 30_000; // The original Playwright wait budget, shared by both setups.
    let press;
    let latePress;
    for (let attempt = 0; attempt < 2; attempt++) {
      await pressed.evaluate((node, canRearm) => {
        const scroller = node.closest(".workspace-scroll");
        const origin = scroller.scrollTop;
        const destination = origin - 120;
        let first;
        delete window.__hzSmoothDown;
        let sampled;
        window.addEventListener(
          "pointerdown",
          (event) => {
            sampled = {
              trusted: event.isTrusted,
              primary: event.isPrimary && event.button === 0,
              control: node.contains(event.target) && node.tagName === "BUTTON",
              origin,
              destination,
              down: scroller.scrollTop,
              top: node.getBoundingClientRect().top,
            };
            if (
              canRearm &&
              sampled.trusted &&
              sampled.primary &&
              sampled.control &&
              first > destination &&
              first < origin &&
              sampled.down === destination &&
              event.cancelable
            ) {
              // The animation ended before input arrived. Only this setup miss is intercepted,
              // before product document capture. A later in-flight press propagates normally.
              event.preventDefault();
              event.stopImmediatePropagation();
              sampled.discarded = event.defaultPrevented;
              const discard = new AbortController();
              window.__hzSmoothDiscard = { controller: discard, control: node };
              window.addEventListener(
                "click",
                (click) => {
                  if (click.isTrusted && click.composedPath().includes(node)) {
                    click.preventDefault();
                    click.stopImmediatePropagation();
                  }
                },
                { capture: true, signal: discard.signal },
              );
            }
          },
          { capture: true, once: true },
        );
        // Request the physical press directly from the first native scroll update.
        const pressOnProgress = () => {
          const current = scroller.scrollTop;
          if (current >= origin) return;
          first = current;
          scroller.removeEventListener("scroll", pressOnProgress);
          window.__hzPressOnSmoothScroll().then(
            () => (window.__hzSmoothDown = { first, press: sampled }),
            (error) => (window.__hzSmoothDown = { error: String(error) }),
          );
        };
        scroller.addEventListener("scroll", pressOnProgress, { passive: true });
        scroller.scrollTo({ top: destination, behavior: "smooth" });
      }, attempt === 0);
      const timeout = setupDeadline - performance.now();
      assert.ok(timeout > 0, "the smooth-scroll input setup must fit the original wait budget");
      const down = await page.waitForFunction(() => window.__hzSmoothDown, undefined, { timeout });
      const { first, press: observed, error } = await down.jsonValue();
      assert.equal(error, undefined, "Playwright must deliver the physical press");
      assert.equal(observed?.trusted, true, "scroll pressure must originate from a trusted physical press");
      assert.equal(observed.primary, true, "scroll pressure must use the primary pointer and button");
      assert.equal(observed.control, true, "scroll pressure must press the calendar's own button");
      assert.ok(observed.origin > 120, "the controlled press must have real workspace scroll distance");
      assert.equal(observed.origin - observed.destination, 120);
      assert.ok(observed.down < observed.origin, "native smooth scrolling must progress before the physical press");
      if (observed.discarded) {
        latePress = observed;
        await page.mouse.up();
        const reset = await pressed.evaluate(
          async (node, { origin, point }) => {
            const { controller, control } = window.__hzSmoothDiscard;
            const stillThere = () => node === control && node.isConnected;
            if (!stillThere()) return { same: false };
            const scroller = node.closest(".workspace-scroll");
            scroller.scrollTo({ top: origin, behavior: "instant" });
            // Keep canceling a queued native click until the release and scroll reset have rendered.
            await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
            const same = stillThere();
            if (same) {
              controller.abort();
              delete window.__hzSmoothDiscard;
            }
            return {
              same,
              scroll: scroller.scrollTop,
              hit: node.contains(document.elementFromPoint(point.x, point.y)),
            };
          },
          { origin: observed.origin, point },
        );
        assert.equal(reset.same, true, "the discarded press must leave the calendar open, with its own button");
        assert.equal(reset.scroll, observed.origin, "the re-armed scroll must start at the original position");
        assert.equal(reset.hit, true, "the original physical pointer must still hit the button");
        continue;
      }
      assert.ok(
        observed.down > observed.destination,
        `native smooth scrolling must still be unfinished at the press (first: ${first}, press: ${observed.down}, destination: ${observed.destination})`,
      );
      press = observed;
      break;
    }
    assert.ok(press, "one physical press must arrive during native smooth scrolling");
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    // Keep the real press held beyond the observed hosted 184ms interval; no retargeting or click replay.
    await new Promise((resolve) => setTimeout(resolve, 250));
    const held = await pressed.evaluate((node) => ({
      scroll: node.closest(".workspace-scroll").scrollTop,
      top: node.getBoundingClientRect().top,
    }));
    if (process.argv[5])
      writeFileSync(join(process.argv[5], "smooth-press.json"), JSON.stringify({ press, held, latePress }, null, 2));
    assert.equal(held.scroll, press.down, "native scroll must remain at the physical press position");
    assert.equal(held.top, press.top, "the pressed button must remain at its physical press position");
    await page.mouse.up();
  }
  if (workspaceScroll) {
    await pressed.waitFor({ state: "detached" }); // the press did what the button says
    await toChat(page);
  }
  await replyActivity.click();
  const replyEvents = replyActivity.locator("..");
  await replyEvents.getByText("agent:propose · requested").waitFor();
  await replyEvents.getByText("agent:propose · completed").waitFor();
  await replyEvents.getByText("profile:propose · requested").waitFor();
  await replyEvents.getByText("profile:propose · completed").waitFor();
  replyDisclosureTrace = await disclosureDiagnostics(page);
  const overflow = await replyEvents.evaluate((node) => node.scrollWidth > node.clientWidth);
  assert.equal(overflow, false, "recorded activity must fit the phone viewport");
  // The reply and its tool activity are the conversation, pressed above before the page opens, as a person finds it:
  // open the Heinzel's page only now, for the reviews.
  await openDetails(page, { show: "page" });
  await openRecords(page);
  const terms = page.getByRole("region", { name: "Proposed Heinzel terms" });
  await watchDisclosure(terms.getByText("Review proposed terms"), "proposed-terms");
  // Opening the page grows it while the chat smooth-scrolls the shared workspace to its composer. A press during that
  // scroll goes down on the summary and up on the text below it, so the click toggles nothing (candidate #1123,
  // bead njfnz). Press only once the summary has stopped moving.
  await scrollSettled(terms.getByText("Review proposed terms"));
  await terms.getByText("Review proposed terms").click();
  await terms.getByText("Prepare a private draft from my context.").waitFor();
  await pressOnCard(terms.getByRole("button", { name: "Review these terms" }));
  await pressOnCard(terms.getByRole("button", { name: "Do it" }));
  await terms.getByText("These exact terms were accepted.").waitFor();
  const schedules = recurringTurns(page);
  await watchDisclosure(schedules.locator("summary").first(), "recurring-turns");
  await scrollSettled(schedules.locator("summary").first());
  await schedules.locator("summary").first().click();
  await schedules.getByRole("button", { name: "Propose recurring turns" }).click();
  await schedules.getByRole("button", { name: "Review this schedule" }).click();
  await pressOnCard(schedules.getByRole("button", { name: "Do it", exact: true }));
  await schedules.getByText(/Approved; the daemon must be running/).waitFor();
  await schedules.getByRole("button", { name: "Pause future turns" }).click();
  await schedules.getByText(/Every 5 minutes · paused/).waitFor();
  // The chat's suggested look waits under "Customize"; Take it applies it at once, with Undo.
  const own = page.locator("main");
  await own.getByRole("tab", { name: "Customize" }).press("Enter");
  // The page shows it at once and hz has it a moment later: read hz only then.
  const saved = page.waitForResponse(
    (response) => new URL(response.url()).pathname === "/api/heinzel/profile" && response.request().method() === "POST",
  );
  await own.getByRole("button", { name: "Take it" }).click();
  assert.equal((await saved).status(), 200);
  await own.getByRole("button", { name: "Undo" }).waitFor();
  await own.getByRole("heading", { level: 1, name: "Inside Mira" }).waitFor();
  const state = await page.evaluate(async () => {
    const session = new URLSearchParams(location.search).get("chat");
    const authorization = `Bearer ${sessionStorage.getItem("hz.token")}`;
    async function get(path) {
      const r = await fetch(path, { headers: { Authorization: authorization } });
      if (!r.ok) throw Error(`read ${r.status}`);
      return r.json();
    }
    return {
      session: await get(`/api/heinzel/session?session_id=${session}`),
      activity: await get(`/api/heinzel/tool-activity?session_id=${session}`),
    };
  });
  assert.equal(state.session.schedule, null);
  assert.equal(state.session.name, "Mira");
  assert.deepEqual(
    state.activity.items.map(({ tool, status }) => [tool, status]),
    [
      ["agent:propose", "requested"],
      ["agent:propose", "completed"],
      ["profile:propose", "requested"],
      ["profile:propose", "completed"],
    ],
  );
  // The AI fails at its first request: that is an answer too, and the next message can be written at once.
  await toChat(page);
  await page.getByLabel(/^Message /).fill("Continue with the draft.");
  await page.getByRole("button", { name: "Send" }).click();
  await page.locator('[data-turn-ending="provider"]').waitFor();
  await page.getByText(/your Claude subscription reached its usage limit/).waitFor();
  // Signed out, a turn never begins: the message has no answer.
  const signedOut = join(process.argv[5], "signed-out");
  writeFileSync(signedOut, "");
  await page.getByLabel(/^Message /).fill("Continue after the interruption.");
  await page.getByRole("button", { name: "Send" }).click();
  // One line under the bubble says what happened and offers both ways on; it is there again after a reload.
  const unanswered = page
    .locator('[data-message-speaker="you"]')
    .filter({ hasText: "Continue after the interruption." })
    .locator('[data-message-state="not-answered"]');
  // Once hz knows by itself that the sign-in is gone, it says so in one place, at the message box, with the way back.
  const why = unanswered
    .getByText(/not signed in/)
    .or(page.getByText(/needs you to sign in/))
    .first();
  await why.waitFor();
  await unanswered
    .getByRole("button", { name: "Try again" })
    .or(page.getByText("Sign in", { exact: true }))
    .first()
    .waitFor();
  assert.equal(await page.getByLabel(/^Message /).isEnabled(), false, "the message waits for a decision");
  await page.reload();
  await revealChat(page);
  await why.waitFor();
  const ready = Promise.withResolvers();
  const release = Promise.withResolvers();
  const inserted = Promise.withResolvers();
  if (latePage) {
    await page.route("**/api/system/doctor", async (route) => {
      const response = await route.fetch();
      ready.resolve();
      await release.promise;
      await route.fulfill({ response });
      inserted.resolve();
    });
  }
  // Back on /doctor, whose late report grows the page above the chat (the Heinzel's page reads no report).
  const list = new URL(page.url());
  list.pathname = "/doctor";
  list.search = `?chat=${list.searchParams.get("chat")}`;
  // The provider checks can place the sign-in explanation in the composer or in the failure line. Finish the new
  // page's checks before measuring the button, without requiring one of those layouts.
  const composerReady = latePage
    ? Promise.all(
        ["/api/ai/access/list", "/api/heinzel/level"].map(async (path) => {
          const response = await page.waitForResponse(
            (response) =>
              response.ok() &&
              new URL(response.url()).pathname === path &&
              new URL(page.url()).pathname === list.pathname,
          );
          await response.finished();
        }),
      )
    : null;
  await page.goto(list.href);
  await revealChat(page);
  const leave = unanswered.getByRole("button", { name: "Leave it" });
  await leave.waitFor();
  await watchDisclosure(leave, "leave-it-after-reload");
  if (latePage) {
    await Promise.all([ready.promise, composerReady]);
    await leave.and(page.locator(":enabled")).waitFor();
    await leave.scrollIntoViewIfNeeded();
    await scrollSettled(leave, { scrollend: false });
    const box = await leave.boundingBox();
    assert.ok(box);
    const pointer = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    const underPointer = () =>
      leave.evaluate((node, { x, y }) => node.contains(document.elementFromPoint(x, y)), pointer);
    const doctor = page.locator("#content");
    const report = doctor.locator("table tbody tr").first();
    const before = await doctor.evaluate((node) => ({
      rectHeight: node.getBoundingClientRect().height,
      scrollHeight: node.scrollHeight,
    }));
    assert.equal(await report.count(), 0, "the Doctor report is still held");
    await page.evaluate(() => {
      window.__hzHoldPageResize = true;
    });
    try {
      await page.mouse.move(pointer.x, pointer.y);
      assert.equal(await underPointer(), true, "the mouse is on Leave it before pointerdown");
      await page.mouse.down();
      assert.equal(await underPointer(), true, "Leave it is under the held pointer before the report arrives");
      release.resolve();
      await inserted.promise;
      // On a phone the Doctor page is inert behind Chat. Require its report and layout growth there too.
      await report.waitFor({ state: "attached" });
      await page.waitForFunction(
        (height) => document.getElementById("content").scrollHeight > height,
        before.scrollHeight,
      );
      await pageHasGrown(page, before.rectHeight);
      assert.equal(await underPointer(), true, "the late Doctor report keeps the held Leave it under the mouse");
      await page.mouse.up();
      const { records } = (await disclosureDiagnostics(page)).at(-1);
      const events = records.filter(({ kind }) => ["pointerdown", "pointerup", "click"].includes(kind));
      assert.deepEqual(
        events.map(({ kind, trusted, original, path, x, y }) => ({
          kind,
          trusted,
          hit: path.some(({ id }) => id === original.id),
          atPointer: Math.abs(x - pointer.x) <= 1 && Math.abs(y - pointer.y) <= 1,
        })),
        ["pointerdown", "pointerup", "click"].map((kind) => ({ kind, trusted: true, hit: true, atPointer: true })),
        "the original Leave it receives the trusted press, release and click at the same point",
      );
    } finally {
      await page.evaluate(() => window.__hzReleasePageResize());
    }
  } else await leave.click();
  // The turn is set aside, its message stays with a quiet mark, and the composer takes the next one.
  await page.locator('[data-message-state="left"]').waitFor();
  // Only now: with the sign-in back, hz answers a message that still waits by itself.
  rmSync(signedOut);
  const composer = page.getByLabel(/^Message /);
  await composer.fill("Please continue with the draft.");
  const submit = page.getByRole("button", { name: "Send" });
  trace.push(`before-submit enabled=${await submit.isEnabled()} input=${(await composer.inputValue()).length}`);
  assert.equal(await composer.inputValue(), "Please continue with the draft.");
  const accepted = page.waitForResponse(
    (response) => response.request().method() === "POST" && new URL(response.url()).pathname === "/api/heinzel/chat",
  );
  const answered = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" && new URL(response.url()).pathname === "/api/stream/heinzel/answer-chat",
  );
  const rendered = page.getByText("I prepared proposals for your review.").nth(1).waitFor({ timeout: 30000 });
  await submit.click();
  const [acceptResponse, answerResponse] = await Promise.all([accepted, answered, rendered]);
  assert.equal(acceptResponse.status(), 200, "the new message must be accepted");
  assert.equal(answerResponse.status(), 200, "the new message must receive an answer");
  const disclosures = await disclosureDiagnostics(page);
  if (process.argv[5])
    writeFileSync(
      join(process.argv[5], "generic-disclosures.json"),
      JSON.stringify([...replyDisclosureTrace, ...disclosures], null, 2),
    );
  console.log(JSON.stringify({ accepted: true }));
} catch (error) {
  const message = error instanceof Error ? (error.stack ?? error.message) : String(error);
  const visible = await page
    .locator("body")
    .innerText()
    .catch(() => "");
  const disclosures = await disclosureDiagnostics(page);
  if (process.argv[5])
    writeFileSync(
      join(process.argv[5], "generic-disclosures.json"),
      JSON.stringify([...replyDisclosureTrace, ...disclosures], null, 2),
    );
  const diagnostic = `${message}\n${visible}\nHTTP trace: ${trace.join(" | ")}\nDisclosure trace: ${JSON.stringify(disclosures)}`;
  process.stderr.write(`${diagnostic.replaceAll(decodeURIComponent(token), "<redacted-session>")}\n`);
  process.exitCode = 1;
} finally {
  await context.close();
  await browser.close();
}
