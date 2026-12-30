import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import {
  cardTakesPresses,
  createHeinzelWith,
  lookInside,
  openAppWithSetupClosed,
  openChatJourney,
  openDetails,
  openRecords,
  openStepsTaken,
  pageHasGrown,
  pressOnCard,
  recurringTurns,
  revealChat,
  runDaemonTurn,
  toChat,
  toPage,
} from "./chat-ready.mjs";
import { disclosureDiagnostics, watchDisclosure } from "./disclosure-diagnostics.mjs";
import { settleRoutes } from "./route-settlement.mjs";
import { scrollSettled } from "./settle.mjs";
import { scaled } from "./timing.mjs";

const { axe, browser, context, page, token, url } = await openChatJourney();
await page.addInitScript(() => {
  window.__hzFieldEvents = [];
  for (const type of ["focusin", "focusout", "beforeinput", "input", "change"]) {
    document.addEventListener(
      type,
      (event) => {
        const node = event.target;
        if (!(node instanceof HTMLElement)) return;
        if (window.__hzFieldEvents.length > 100) window.__hzFieldEvents.shift();
        window.__hzFieldEvents.push({
          type,
          tag: node.tagName,
          inputType: node.getAttribute("type"),
          length: typeof node.value === "string" ? node.value.length : null,
          connectedReview: !!node.closest('[aria-label="Connected read review"]'),
          active: document.activeElement === node,
          trusted: event.isTrusted,
        });
      },
      true,
    );
  }
});
const lateActivity = process.argv[6] === "late-activity";
if (lateActivity) {
  // Reproduce the hosted ordering: page DOM growth is committed between press/release, while its resize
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
// Only fixed stages, schema predicates and status categories: never request IDs, tokens or provider payloads.
const proposalTrace = [];
const proposalPaths = new Map([
  ["/api/heinzel/propose-rolling-connected-read", "rolling"],
  ["/api/heinzel/propose-connected-read", "fixed"],
  ["/api/heinzel/prepare-suggested-source", "suggested"],
]);
const traceProposal = (event) => {
  proposalTrace.push(event);
  if (proposalTrace.length > 16) proposalTrace.shift();
};
page.on("request", (request) => {
  const stage = proposalPaths.get(new URL(request.url()).pathname);
  if (!stage || request.method() !== "POST") return;
  let body;
  try {
    body = request.postDataJSON();
  } catch {
    /* Record no arbitrary parse output. */
  }
  traceProposal({
    kind: "request",
    stage,
    windowPolicy: !!body?.window_policy,
    fixedWindow: Object.hasOwn(body?.fixed_arguments ?? {}, "window"),
    validLookback: Number.isInteger(body?.window_policy?.lookback_seconds),
    validLookahead: Number.isInteger(body?.window_policy?.lookahead_seconds),
    expectedTimezone: body?.window_policy?.timezone === "Europe/Berlin",
  });
});
page.on("response", async (response) => {
  const stage = proposalPaths.get(new URL(response.url()).pathname);
  if (!stage || response.request().method() !== "POST") return;
  let category = response.ok() ? "success" : "http-error";
  if (!response.ok()) {
    try {
      const body = await response.json();
      if (typeof body?.error === "string" && body.error.includes("This session has another writer"))
        category = "busy-writer";
      else if (Array.isArray(body?.detail)) category = "schema-validation";
    } catch {
      category = "unreadable-error";
    }
  }
  traceProposal({ kind: "response", stage, status: response.status(), category });
});
const revocations = [];
let latePage;
const revocationPath = "/api/heinzel/revoke-connected-read";
page.on("request", (request) => {
  if (new URL(request.url()).pathname === revocationPath && request.method() === "POST")
    revocations.push({ kind: "request" });
});
page.on("response", (response) => {
  if (new URL(response.url()).pathname === revocationPath && response.request().method() === "POST")
    revocations.push({ kind: "response", status: response.status() });
});
try {
  // Setup closes only after the profile answered and the splash left (chat-ready.mjs); a known person starts it.
  await openAppWithSetupClosed(page, url);
  await createHeinzelWith(page, "Read my selected source.");
  await openDetails(page);
  await openRecords(page);
  await toChat(page);
  await page.getByRole("button", { name: "Send" }).click();
  await page.getByText("Read complete.").waitFor({ timeout: scaled(30000) });
  await toPage(page);
  const terms = page.getByRole("region", { name: "Proposed Heinzel terms" });
  await pressOnCard(terms.getByRole("button", { name: "Review these terms" }));
  await pressOnCard(terms.getByRole("button", { name: "Do it" }));
  await terms.getByText("These exact terms were accepted.").waitFor();
  await toChat(page);
  await page.getByLabel(/^Message /).fill("Suggest an interval for this agent.");
  await page.getByRole("button", { name: "Send" }).click();
  await page.getByText("Suggest an interval for this agent.").waitFor();
  await page
    .getByText("Read complete.")
    .nth(1)
    .waitFor({ timeout: scaled(30000) });
  await toPage(page);
  const panel = page.getByRole("region", { name: "Connected read review" });
  // Fill each field and wait until a rendered frame still shows it, so the press below submits what the form holds. A
  // commit that lands mid-keystroke (the chat turn ending) once wrote older state over a typed value (bead p0hz).
  const rendered = () =>
    page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  const entered = async (label, value) => {
    const field = panel.getByLabel(label);
    const original = await field.elementHandle();
    await original.evaluate((node) => {
      node.__hzInputTrace = [];
      for (const type of ["focus", "beforeinput", "input", "change", "blur"]) {
        node.addEventListener(
          type,
          (event) => {
            if (node.__hzInputTrace.length < 20)
              node.__hzInputTrace.push({ type, length: node.value.length, trusted: event.isTrusted });
          },
          { capture: true, once: true },
        );
      }
    });
    await field.fill(value);
    await rendered();
    const held = await field.inputValue();
    writeFileSync(
      join(process.argv[4], `input-trace-${label.replaceAll(/[^a-zA-Z]/g, "-")}.json`),
      JSON.stringify(
        await field.evaluate((node) => ({
          events: window.__hzFieldEvents,
          active: document.activeElement === node,
          rect: node.getBoundingClientRect().toJSON(),
          scroll: document.querySelector(".workspace-scroll")?.scrollTop,
          length: node.value.length,
        })),
        null,
        2,
      ),
    );
    if (held !== value) {
      const trace = await original.evaluate((node) => ({
        connected: node.isConnected,
        events: node.__hzInputTrace,
        length: node.value.length,
      }));
      console.error(
        "review-input-lifetime",
        JSON.stringify({ label, held, ...trace, page: await page.evaluate(() => window.__hzFieldEvents) }),
      );
    }
    assert.equal(held, value, `${label} must keep the entered value after a render`);
  };
  await panel.getByLabel("Read operation").selectOption("calendar.events");
  if (process.argv[5] === "rolling") {
    const rollingChoice = panel.getByRole("checkbox", { name: /Use a rolling window/ });
    await rollingChoice.check();
    await rendered();
    assert.equal(await rollingChoice.isChecked(), true, "the rolling window choice must stay on after a render");
    await entered("Lookback seconds", "60");
    await entered("Lookahead seconds", "600");
    // The display time zone is a picker now: open it, search, take the match, as a person does.
    await pressOnCard(panel.getByRole("button", { name: /^Display time zone:/ }));
    await page.getByRole("combobox", { name: "Search time zones" }).fill("Europe/Berlin");
    await page.getByRole("combobox", { name: "Search time zones" }).press("Enter");
    await panel.getByRole("button", { name: /^Display time zone: Berlin · Europe\/Berlin/ }).waitFor();
    await rendered();
    assert.equal(
      await panel.getByRole("button", { name: /^Display time zone: Berlin · Europe\/Berlin/ }).count(),
      1,
      "the display time zone must stay picked after a render",
    );
    await entered("Fixed arguments (JSON)", "{}");
  } else {
    await entered(
      "Fixed arguments (JSON)",
      JSON.stringify({ window: { since: "2026-01-01T00:00:00Z", until: "2026-01-02T00:00:00Z" } }),
    );
  }
  // On a slow machine the page above can come late and leave the button under the page's head, which stays at the top,
  // and more than a second passes after the last key, so that a scroll no longer counts as the person's own
  // (steadyPress). Start from there each time: a press that lifts the button out at the last moment is not taken.
  const prepare = panel.getByRole("button", { name: "Prepare review" });
  const covered = await prepare.evaluate(async (node) => {
    const head = document.querySelector("main [data-inside-head]").getBoundingClientRect();
    const middle = () => {
      const { top, height } = node.getBoundingClientRect();
      return top + height / 2;
    };
    node.closest(".workspace-scroll").scrollBy({ top: middle() - (head.top + head.height / 2), behavior: "instant" });
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const { left, width } = node.getBoundingClientRect();
    return !node.contains(document.elementFromPoint(left + width / 2, middle()));
  });
  assert.equal(covered, true, "the walk starts with the button under the page's head");
  await page.waitForTimeout(1100);
  await pressOnCard(prepare);
  // The proposal either appears or the form says it could not be prepared: fail on the alert at once, with the values
  // the form held, instead of waiting out the locator timeout.
  const refused = panel.getByRole("alert").filter({ hasText: "The action could not be verified" });
  await panel.getByText("Account: fixture-account").or(refused).first().waitFor();
  if (await refused.isVisible()) {
    const held = await panel.evaluate((node) =>
      [...node.querySelectorAll("input, textarea, select")].map((field) => [
        field.closest("label")?.textContent?.trim().slice(0, 40) ?? field.tagName,
        field.type === "checkbox" ? field.checked : field.value,
      ]),
    );
    assert.fail(`Prepare review was refused; the form held ${JSON.stringify(held)}`);
  }
  await panel.getByText("Provider-reported candidate read: Candidate metadata may be filtered locally.").waitFor();
  await pressOnCard(panel.getByRole("button", { name: "Review access" }));
  await panel.getByRole("heading", { name: "Review connected read" }).waitFor();
  await cardTakesPresses(panel);
  await page.evaluate(axe);
  const violations = await panel.evaluate(async (node) => (await window.axe.run(node)).violations.map(({ id }) => id));
  assert.deepEqual(violations, []);
  await pressOnCard(panel.getByRole("button", { name: "Do it" }));
  await panel.getByText(/Recorded state: approved/).waitFor();
  const schedule = recurringTurns(page);
  await watchDisclosure(schedule.getByText("Recurring Heinzel turns", { exact: true }), "recurring-turns");
  await schedule.getByText("Recurring Heinzel turns", { exact: true }).click();
  await schedule.getByText(/Suggested interval: every 7 minutes/).waitFor();
  assert.equal(await schedule.getByLabel("Every (minutes)").inputValue(), "5");
  await pressOnCard(schedule.getByRole("button", { name: "Use interval in preview" }));
  assert.equal(await schedule.getByLabel("Every (minutes)").inputValue(), "7");
  const consent = await schedule.getByRole("checkbox", { name: /Allow the separately approved calendar.events/ });
  assert.equal(await consent.isChecked(), false);
  await consent.check();
  await schedule.getByLabel("Requests per turn").fill("4");
  await pressOnCard(schedule.getByRole("button", { name: "Propose recurring turns" }));
  await pressOnCard(schedule.getByRole("button", { name: "Review this schedule" }));
  await schedule.getByText("Provider-reported candidate read: Candidate metadata may be filtered locally.").waitFor();
  const card = schedule.getByRole("heading", { name: "Review Heinzel schedule" }).locator("../..");
  assert.match(await card.innerText(), /420/);
  assert.match(await card.innerText(), /fixture-account/);
  assert.match(await card.innerText(), /fixture-read/);
  if (process.argv[5] === "rolling") assert.match(await card.innerText(), /rolling-window/);
  assert.doesNotMatch(await card.innerText(), /approval_proof/);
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
  if (process.argv[6] === "late-page" || lateActivity) {
    const ready = Promise.withResolvers();
    const release = Promise.withResolvers();
    const inserted = Promise.withResolvers();
    // "Done" grows late when the list of what was changed answers ("History" appears above the reviews), as /doctor did
    // when its report answered: hold that answer between a press and its release.
    await page.route("**/api/heinzel/changes?*", async (route) => {
      const response = await route.fetch();
      ready.resolve();
      await release.promise;
      await route.fulfill({ response });
      inserted.resolve();
    });
    latePage = { ready: ready.promise, release: release.resolve, inserted: inserted.promise };
  }
  await runDaemonTurn(page, process.argv[4], session);
  await toChat(page);
  await openStepsTaken(page);
  const activity = page.getByText(/Tool activity for this reply/).nth(2);
  await watchDisclosure(activity, "daemon-activity");
  if (lateActivity) {
    await latePage.ready;
    await activity.hover();
    // The new reply's smooth scroll can still be moving the disclosure after hover (WebKit run 48785837298): let it
    // end, then hover again, so the pointer is taken from the box the press will hit and the scroll cannot resume
    // under it. The late page growth below is the only layout change between press and release.
    await scrollSettled(activity);
    await activity.hover();
    const box = await activity.boundingBox();
    assert.ok(box);
    const pointer = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    const priorHeight = await page.locator("#content").evaluate((node) => node.getBoundingClientRect().height);
    await page.evaluate(() => {
      window.__hzHoldPageResize = true;
    });
    try {
      await page.mouse.down();
      latePage.release();
      await latePage.inserted;
      await pageHasGrown(page, priorHeight);
      const stillUnderPointer = await activity.evaluate(
        (node, { x, y }) => node.contains(document.elementFromPoint(x, y)),
        pointer,
      );
      await page.mouse.up();
      assert.equal(stillUnderPointer, true, "late page loading keeps the pressed disclosure under the pointer");
    } finally {
      await page.evaluate(() => window.__hzReleasePageResize());
    }
  } else await activity.click();
  await page
    .getByText(/connected_read · completed/)
    .first()
    .waitFor({ timeout: scaled(30000) });
  await page.getByText("Approved read: first recorded result.").waitFor();
  assert.equal(await page.getByText("Approved read: first recorded result.").count(), 1);
  // The comparison of its reads is for programmers, at the very end of what it did.
  await lookInside(page, "Done");
  await page.getByRole("button", { name: "For programmers" }).click();
  await page.getByText(/this is not event deduplication or complete history/i).waitFor();
  await page.keyboard.press("Escape");
  await toPage(page);
  const revoke = panel.getByRole("button", { name: "Revoke this grant" });
  if (latePage && !lateActivity) {
    await latePage.ready;
    await revoke.hover();
    // A prior disclosure can finish scrolling after hover. Reacquire the real target before pressing.
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await revoke.hover();
    const target = await revoke.elementHandle();
    assert.ok(target);
    // The reload's ?chat= link starts a smooth scroll to the chat, whose first frames move by less than half a pixel,
    // so two equal frames do not mean it ended. Settled is: the control and every scrolled ancestor unchanged for ten
    // frames and 0.7 seconds, else the scroll resumes under the press and revoke leaves the pointer (bead z2i2b). A card
    // also takes no press in the first half second after it moved (steadyPress), as `pressOnCard` knows.
    await target.evaluate(async (node) => {
      const deadline = performance.now() + 3000;
      const geometry = () => {
        const rect = node.getBoundingClientRect();
        const scrolls = [];
        for (let element = node.parentElement; element; element = element.parentElement)
          scrolls.push(element.scrollTop);
        return [rect.left, rect.top, rect.width, rect.height, ...scrolls];
      };
      let before = geometry();
      let still = 0;
      let since = performance.now();
      while (performance.now() < deadline) {
        await new Promise((resolve) => requestAnimationFrame(resolve));
        const after = geometry();
        if (after.every((value, index) => Math.abs(value - before[index]) < 0.5)) {
          still += 1;
          if (still >= 10 && performance.now() - since >= 700) return;
        } else {
          still = 0;
          since = performance.now();
        }
        before = after;
      }
      throw new Error("Revoke geometry did not settle before the press.");
    });
    const pointer = await target.evaluate((node) => {
      const rect = node.getBoundingClientRect();
      const left = Math.max(0, rect.left),
        right = Math.min(innerWidth, rect.right);
      const top = Math.max(0, rect.top),
        bottom = Math.min(innerHeight, rect.bottom);
      return right > left && bottom > top ? { x: (left + right) / 2, y: (top + bottom) / 2 } : null;
    });
    assert.ok(pointer);
    await page.mouse.move(pointer.x, pointer.y);
    assert.equal(
      await target.evaluate((node, { x, y }) => node.contains(document.elementFromPoint(x, y)), pointer),
      true,
      "revoke is under the pointer before the press",
    );
    await target.evaluate((node) => {
      window.__hzRevokePress = false;
      document.addEventListener(
        "pointerdown",
        (event) => {
          window.__hzRevokePress = event.isTrusted && node.contains(event.target);
        },
        { capture: true, once: true },
      );
    });
    const priorHeight = await page.locator("#content").evaluate((node) => node.getBoundingClientRect().height);
    // Deliver the real pending page report between the same physical press and release as a normal click.
    let pressed = false;
    try {
      await page.mouse.down();
      pressed = true;
      assert.equal(await page.evaluate(() => window.__hzRevokePress), true, "the trusted press reached revoke");
      latePage.release();
      await latePage.inserted;
      await pageHasGrown(page, priorHeight);
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      assert.equal(
        await target.evaluate(
          (node, { x, y }) => node.isConnected && node.contains(document.elementFromPoint(x, y)),
          pointer,
        ),
        true,
        "late page loading keeps revoke under the pressed pointer",
      );
    } finally {
      latePage.release();
      if (pressed) await page.mouse.up();
    }
  } else await pressOnCard(revoke);
  await panel.getByText(/Recorded state: revoked/).waitFor();
  assert.deepEqual(revocations, [{ kind: "request" }, { kind: "response", status: 200 }]);
  const saved = await page.evaluate(async (session) => {
    const credential = sessionStorage.getItem("hz.token") ?? localStorage.getItem("hz.device");
    const response = await fetch(`/api/heinzel/connected-read-state?${new URLSearchParams({ session_id: session })}`, {
      headers: { Authorization: `Bearer ${credential}` },
    });
    return { status: response.status, grant: (await response.json()).status };
  }, session);
  assert.deepEqual(saved, { status: 200, grant: "revoked" });
  await page.reload();
  await revealChat(page);
  await openDetails(page);
  await openRecords(page);
  await watchDisclosure(schedule.getByText("Recurring Heinzel turns", { exact: true }), "recurring-turns-after-reload");
  await schedule.getByText("Recurring Heinzel turns", { exact: true }).click();
  await schedule.getByText(/stale · contract revision/).waitFor();
  assert.equal(await panel.evaluate((node) => node.scrollWidth > node.clientWidth), false);
  console.log(JSON.stringify({ accepted: true }));
} catch (error) {
  const message = error instanceof Error ? (error.stack ?? error.message) : String(error);
  const visible = await page
    .locator("body")
    .innerText()
    .catch(() => "");
  const layout = await page
    .evaluate(() => {
      const summary = [...document.querySelectorAll("summary")].find(
        (node) => node.textContent === "Recurring Heinzel turns",
      );
      const ancestors = [];
      for (let node = summary; node; node = node.parentElement) {
        const box = node.getBoundingClientRect();
        const style = getComputedStyle(node);
        ancestors.push({
          tag: node.tagName,
          className: node.className,
          hidden: node.hidden,
          inert: node.inert,
          display: style.display,
          visibility: style.visibility,
          width: box.width,
          height: box.height,
          ariaHidden: node.getAttribute("aria-hidden"),
        });
      }
      return {
        ancestors,
        tabs: [...document.querySelectorAll('[role="tab"]')].map((node) => ({
          text: node.textContent,
          selected: node.getAttribute("aria-selected"),
        })),
      };
    })
    .catch(() => null);
  await page.screenshot({ path: join(process.argv[4], `scheduled-${process.argv[3]}-failure.png`) }).catch(() => {});
  const form = await page
    .getByRole("region", { name: "Connected read review" })
    .evaluate((node) => {
      const inputs = [...node.querySelectorAll("input")];
      const textarea = node.querySelector("textarea");
      let fixedObject = false;
      try {
        const value = JSON.parse(textarea?.value ?? "");
        fixedObject = !!value && typeof value === "object" && !Array.isArray(value);
      } catch {
        /* Fixed predicate only. */
      }
      return {
        rolling: inputs.some((input) => input.type === "checkbox" && input.checked),
        numericTerms: inputs
          .filter((input) => input.type === "number")
          .map((input) => input.value !== "" && Number.isInteger(Number(input.value))),
        expectedTimezone: inputs.some((input) => input.value === "Europe/Berlin"),
        fixedObject,
      };
    })
    .catch(() => null);
  const disclosures = await disclosureDiagnostics(page);
  const diagnostic = `${message}\n${visible}\nLayout: ${JSON.stringify(layout)}\nDisclosure trace: ${JSON.stringify(disclosures)}\nRevocation trace: ${JSON.stringify(revocations.slice(-12))}\nProposal trace: ${JSON.stringify(proposalTrace)}\nProposal form: ${JSON.stringify(form)}`;
  process.stderr.write(`${diagnostic.replaceAll(decodeURIComponent(token), "<redacted-session>")}\n`);
  process.exitCode = 1;
} finally {
  try {
    await settleRoutes(page, latePage?.release);
  } finally {
    try {
      await context.close();
    } finally {
      await browser.close();
    }
  }
}
