// Actual mounted footer layout proof with synthetic provider declarations.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { toPage } from "./chat-ready.mjs";
import { fetchOnce } from "./fetch-once.mjs";
import { verifyLayers } from "./layers.mjs";

/** Under this width there is no rail: the navigation leads the bottom bar, and the footer has the rest of it. */
const PHONE = 480;

export function navigationFolded() {
  if (innerWidth < 480) return document.querySelector("[data-phone-navigation]") !== null;
  const sidebar = document.querySelector("aside");
  // The final animated pixel can make a hidden clock fit again between the geometry snapshot and More's click.
  return (
    sidebar.getBoundingClientRect().width <= 57 &&
    sidebar
      .getAnimations()
      .every((animation) => !animation.pending && !["running", "paused"].includes(animation.playState))
  );
}

export async function waitForNavigationFold(page) {
  await page.waitForFunction(navigationFolded);
  // ResizeObserver queues FooterLayout's measurement in rAF; let the final width reach that React commit too.
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
}

export async function addFooterProofItems(page) {
  const entries = Array.from({ length: 6 }, (_, index) => ({
    id: `probe:status-${index}`,
    module: "probe",
    plugin: null,
    order: index,
    refresh: 60,
    problem: null,
    slots: { footer: true },
    item: {
      text: `Probe ${index}`,
      tone: "ok",
      icon: "link",
      ...(index === 0 ? { footer_priority: 900 } : {}),
      detail: [{ text: "A real mounted provider row." }],
    },
  }));
  entries.push({
    id: "probe:local-time",
    module: "probe",
    plugin: null,
    order: 900,
    refresh: 60,
    problem: null,
    slots: { footer: true },
    item: {
      text: "Berlin",
      icon: "globe",
      presentation: "value",
      footer_priority: 1000,
      live: { kind: "clock", zone: "Europe/Berlin" },
      detail: [],
    },
  });
  await page.route("**/api/system/ui/status*", async (route) => {
    const selected = new URL(route.request().url()).searchParams.get("item");
    const injected = entries.filter((entry) => !selected || entry.id === selected);
    if (selected && injected.length) return route.fulfill({ json: injected });
    const response = await fetchOnce(route);
    const body = await response.json();
    await route.fulfill({
      response,
      json: [...body.filter((entry) => !entries.some((item) => item.id === entry.id)), ...injected],
    });
  });
  await page.route("**/api/system/plugin/pending", (route) =>
    route.fulfill({
      json: {
        restart_required: true,
        changes: [{ distribution: "heinzel-probe", change: "installed", version: "1.0.0", themes: [] }],
      },
    }),
  );
  await page.route("**/api/update-status", (route) =>
    route.fulfill({
      json: { current: "0.1.0", latest: "0.2.0", installed_at: null, available: true, supported: true, reason: null },
    }),
  );
  // The pane names what its button installs from the plan it reads when it opens (a preview installs nothing).
  await page.route(
    (address) => address.pathname === "/api/stream/system/update",
    (route) => {
      if (new URL(route.request().url()).searchParams.get("preview") !== "true") return route.fallback();
      const plan = { current: "0.1.0", latest: "0.2.0", core: "", plugins: [], desktop: false, token: "footer-plan" };
      const data = { before: "0.1.0", after: "0.1.0", latest: "0.2.0", updated: false, previewed: true, plan };
      return route.fulfill({
        contentType: "text/event-stream",
        body: `event: result\ndata: ${JSON.stringify({ data })}\n\n`,
      });
    },
  );
}

export async function verifyFooter(page, shots, proofItems = false) {
  await page.locator("#splash").waitFor({ state: "hidden" });
  await page.waitForFunction(() => !document.querySelector("#root")?.hasAttribute("inert"));
  const footer = page.getByRole("contentinfo");
  await footer.locator('[data-footer-content="@version"] button').waitFor();
  await footer.evaluate((bar) => {
    window.footerSyntheticResizes = 0;
    const dispatch = window.dispatchEvent;
    window.dispatchEvent = function (event) {
      if (event.type === "resize") window.footerSyntheticResizes++;
      return dispatch.call(this, event);
    };
    window.footerProofNodes = new Map(
      [...bar.querySelectorAll("[data-footer-content]")].flatMap((part) => {
        const button = part.querySelector("button");
        return button ? [[part.dataset.footerContent, button]] : [];
      }),
    );
  });
  const samples = [];
  // 240px is this footer's minimum verified viewport; smaller widths cannot guarantee room for the pinned controls.
  for (const width of [1600, 1440, 1280, 900, 820, 640, 390, 360, 240]) {
    const height = width === 390 ? 844 : 900;
    await page.setViewportSize({ width, height });
    if (width < 1024) {
      await waitForNavigationFold(page);
      await toPage(page); // the bar belongs to the page: a chat that has the whole screen hides it
    }
    await page.waitForFunction(() => {
      const bar = document.querySelector("footer");
      if (!bar) return false;
      return [...bar.querySelectorAll("[data-footer-part]:not([inert])")].every((part) => {
        const box = part.getBoundingClientRect(),
          parent = bar.getBoundingClientRect();
        return box.left >= parent.left && box.right <= parent.right + 1;
      });
    });
    await page.waitForFunction(() => {
      const bar = document.querySelector("footer");
      const more = bar?.querySelector('[data-footer-content="@more"] button');
      if (!bar || !more) return false;
      const hidden = bar.querySelectorAll('[data-footer-hidden="overflow"]').length > 0;
      const style = getComputedStyle(more);
      const visible =
        style.visibility !== "hidden" && style.display !== "none" && more.getBoundingClientRect().width > 0;
      return hidden === visible;
    });
    // Await the committed capacity for this host, rather than a stale hidden-footer measurement.
    await page.waitForFunction(() => {
      const bar = document.querySelector("footer");
      if (!bar) return false;
      const style = getComputedStyle(bar);
      const available =
        bar.getBoundingClientRect().width -
        parseFloat(style.paddingLeft) -
        parseFloat(style.paddingRight) -
        (parseFloat(style.borderLeftWidth) || 0) -
        (parseFloat(style.borderRightWidth) || 0);
      return Math.abs(Number(bar.dataset.footerWidth) - available) <= 1;
    });
    const geometry = await footer.evaluate((bar) => {
      const bounds = bar.getBoundingClientRect();
      const style = getComputedStyle(bar);
      const parts = [...bar.querySelectorAll("[data-footer-part]")].map((part) => ({
        id: part.dataset.footerPart,
        overflow: part.dataset.footerHidden === "overflow",
        hidden: part.hasAttribute("inert"),
        left: part.getBoundingClientRect().left,
        right: part.getBoundingClientRect().right,
        buttons: [...(part.querySelector("[data-footer-content]")?.querySelectorAll("button") ?? [])]
          .map((button) => button.getBoundingClientRect())
          .map(({ width, height }) => ({ width, height })),
        // The letters a person sees beside an icon. The minutes of the calendar's ring are drawn in the icon itself.
        words: [...(part.querySelector("[data-footer-content]")?.querySelectorAll("button") ?? [])]
          .filter((button) => button.querySelector("svg, img"))
          .flatMap((button) => {
            const texts = document.createTreeWalker(button, NodeFilter.SHOW_TEXT);
            const seen = [];
            while (texts.nextNode()) {
              const text = texts.currentNode;
              if (!/\p{L}/u.test(text.data) || text.parentElement.closest("svg, .sr-only")) continue;
              if (text.parentElement.getBoundingClientRect().width > 1) seen.push(text.data.trim());
            }
            return seen;
          }),
      }));
      const quick = document.querySelector("[data-phone-navigation]");
      return {
        navigation: quick && {
          left: quick.getBoundingClientRect().left,
          right: quick.getBoundingClientRect().right,
          paddingLeft: Number.parseFloat(getComputedStyle(quick).paddingLeft),
        },
        left: bounds.left,
        right: bounds.right,
        paddingLeft: Number.parseFloat(style.paddingLeft),
        paddingRight: Number.parseFloat(style.paddingRight),
        text: bar.textContent,
        parts,
      };
    });
    assert.ok(!geometry.text.includes("🐻"));
    assert.ok(geometry.left >= 0 && geometry.right <= width + 1);
    // The bar's two edges are alike. On a phone the bar begins with the navigation and only ends with the footer, so its
    // left edge is the navigation's; the footer starts right beside it, never over it.
    const phone = width < PHONE;
    assert.equal(
      geometry.navigation !== null,
      phone,
      `The navigation is in the bar only on a phone, not at ${width}px`,
    );
    const leftEdge = phone ? geometry.navigation.left + geometry.navigation.paddingLeft : geometry.paddingLeft;
    assert.ok(
      Math.abs(leftEdge - geometry.paddingRight) <= 1,
      `The bar's edges should be symmetrical at ${width}px: ${leftEdge}px vs ${geometry.paddingRight}px`,
    );
    if (phone)
      assert.ok(geometry.navigation.right <= geometry.left + 1, `The footer covers the navigation at ${width}px`);
    const shown = geometry.parts.filter((part) => !part.hidden);
    for (let index = 1; index < shown.length; index++)
      assert.ok(shown[index - 1].right <= shown[index].left + 1, `Footer controls overlap at ${width}px`);
    const hidden = geometry.parts.filter((part) => part.overflow);
    for (const part of shown)
      for (const button of part.buttons)
        assert.ok(
          button.height >= 32 && button.width >= 32,
          `${part.id} is too small to hit at ${width}px: ${JSON.stringify(button)}`,
        );
    // An icon stands alone at every width; its name is in the pane it opens, in its hover text and under More.
    const words = shown.filter((part) => part.words.length).map((part) => [part.id, ...part.words]);
    assert.deepEqual(words, [], `A word stands beside an icon at ${width}px`);
    if (phone) {
      // Beside the navigation the room is for the countdown to the next meeting, whatever a plugin asks for its item.
      // The version is the first to give way, and everything that did is under More, which is opened below.
      assert.ok(
        shown.some((part) => part.id === "@meeting"),
        `The countdown must stay visible at ${width}px: ${JSON.stringify(geometry)}`,
      );
      assert.ok(
        hidden.some((part) => part.id === "@version"),
        `The version is under More at ${width}px: ${JSON.stringify(geometry)}`,
      );
    } else assert.equal(shown[0]?.id, "@version", JSON.stringify({ width, geometry }));
    if (proofItems) {
      // A clock with the highest priority keeps its place in a whole footer; beside a phone's navigation it may be
      // under More, like the item after it, but never nowhere.
      const reachable = [...shown, ...hidden];
      for (const id of phone ? ["probe:local-time", "probe:status-0"] : ["probe:local-time"])
        assert.ok(
          (phone ? reachable : shown).some((part) => part.id === id),
          `${id} must ${phone ? "be in the bar or under More" : "stay visible"} at ${width}px: ${JSON.stringify(geometry)}`,
        );
      if (width <= 360) assert.ok(hidden.length > 0, `Another control must overflow at ${width}px`);
    }
    const more = footer.getByRole("button", { name: "More status items" });
    const inspectOverflow = async () => {
      try {
        await more.waitFor({ state: "visible", timeout: 1500 });
      } catch {
        // Live text/font measurements can make every item fit after the geometry snapshot. That needs no More.
        if (!(await footer.locator('[data-footer-hidden="overflow"]').count())) return;
        const domState = await footer.evaluate((bar) => {
          const button = bar.querySelector('[data-footer-content="@more"] button');
          const anchor = bar.querySelector('[data-footer-part="@more"]');
          return {
            button: button && {
              rect: button.getBoundingClientRect().toJSON(),
              label: button.getAttribute("aria-label"),
              inert: button.closest("[inert]") !== null,
              ariaHidden: button.closest('[aria-hidden="true"]') !== null,
            },
            anchor: anchor && {
              ariaHidden: anchor.getAttribute("aria-hidden"),
              inert: anchor.hasAttribute("inert"),
              hidden: anchor.getAttribute("data-footer-hidden"),
            },
          };
        });
        assert.fail(
          `Overflow items are present but the accessible More control is not visible at ${width}px: ${JSON.stringify(domState)}`,
        );
      }
      assert.ok(
        await more.isVisible(),
        `Hidden footer controls need a visible More button at ${width}px: ${JSON.stringify(hidden.map((part) => part.id))}`,
      );
      await page.waitForFunction(() => {
        const bar = document.querySelector("footer");
        const button = bar?.querySelector('[data-footer-content="@more"] button');
        const anchor = bar?.querySelector('[data-footer-part="@more"]');
        if (!bar || !button || !anchor || !bar.querySelector('[data-footer-hidden="overflow"]')) return false;
        const visible = button.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true });
        const bounds = button.getBoundingClientRect();
        return visible && bounds.width > 0 && bounds.height > 0 && !anchor.hasAttribute("inert");
      });
      // The role query proves the control is exposed to assistive technology. Keep the actual action scoped to
      // its stable source marker so Chromium does not have to resolve the same accessible name again mid-click.
      const markedMore = footer.locator('[data-footer-content="@more"] button');
      const accessible = await markedMore.evaluate((button) => {
        const ancestors = [];
        for (let element = button; element; element = element.parentElement) {
          const style = getComputedStyle(element);
          ancestors.push({
            tag: element.tagName,
            inert: element.hasAttribute("inert"),
            ariaHidden: element.getAttribute("aria-hidden"),
            display: style.display,
            visibility: style.visibility,
            opacity: style.opacity,
            visible: element.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }),
          });
        }
        return {
          tag: button.tagName,
          role: button.getAttribute("role") ?? (button.tagName === "BUTTON" ? "button" : null),
          name: button.getAttribute("aria-label"),
          ancestors,
        };
      });
      assert.equal(accessible.tag, "BUTTON");
      assert.equal(accessible.role, "button");
      assert.equal(accessible.name, "More status items");
      assert.ok(
        accessible.ancestors.every((ancestor) => !ancestor.inert && ancestor.ariaHidden !== "true" && ancestor.visible),
        `More control has a hidden/inert ancestor at ${width}px: ${JSON.stringify(accessible)}`,
      );
      const roleHandle = await more.elementHandle();
      assert.ok(roleHandle, `More control lost its accessible role/name at ${width}px`);
      assert.equal(
        await markedMore.evaluate((button, resolvedByRole) => button === resolvedByRole, roleHandle),
        true,
        "The accessible More button and its stable footer marker must identify the same mounted control.",
      );
      try {
        await markedMore.click({ timeout: 3000 });
      } catch (error) {
        if (!(await footer.locator('[data-footer-hidden="overflow"]').count())) return;
        const domState = await footer.evaluate((bar) => {
          const describe = (element) => {
            if (!(element instanceof HTMLElement)) return null;
            const style = getComputedStyle(element);
            return {
              tag: element.tagName,
              className: element.className,
              rect: element.getBoundingClientRect().toJSON(),
              visibility: style.visibility,
              display: style.display,
              opacity: style.opacity,
              role: element.getAttribute("role") ?? (element.tagName === "BUTTON" ? "button" : null),
              label: element.getAttribute("aria-label"),
              title: element.getAttribute("title"),
              inert: element.hasAttribute("inert"),
              ariaHidden: element.getAttribute("aria-hidden"),
              visible: element.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }),
            };
          };
          const anchor = bar.querySelector('[data-footer-part="@more"]');
          const button = bar.querySelector('[data-footer-content="@more"] button');
          const ancestors = [];
          for (let element = button; element; element = element.parentElement) ancestors.push(describe(element));
          return {
            viewport: { width: innerWidth, height: innerHeight },
            footer: describe(bar),
            overflow: [...bar.querySelectorAll('[data-footer-hidden="overflow"]')].map(
              (item) => item.dataset.footerPart,
            ),
            ancestors,
            anchor: describe(anchor),
            hit: button
              ? document
                  .elementFromPoint(
                    button.getBoundingClientRect().x + button.getBoundingClientRect().width / 2,
                    button.getBoundingClientRect().y + button.getBoundingClientRect().height / 2,
                  )
                  ?.outerHTML.slice(0, 300)
              : null,
          };
        });
        assert.fail(`Could not open footer overflow at ${width}px: ${JSON.stringify(domState)}; ${error.message}`);
      }
      const popup = page.getByRole("region", { name: "More status items" });
      await popup.waitFor();
      await page.waitForFunction(() => {
        const popup = document.querySelector('section[aria-label="More status items"]');
        const expected = [...document.querySelectorAll('footer [data-footer-hidden="overflow"]')].map(
          (element) => element.dataset.footerPart,
        );
        const shown = [...(popup?.querySelectorAll("[data-footer-host]") ?? [])].map(
          (element) => element.dataset.footerHost,
        );
        return JSON.stringify(shown) === JSON.stringify(expected);
      });
      const placement = await popup.evaluate((element) => ({
        actual: [...element.querySelectorAll("[data-footer-host]")].map((host) => host.dataset.footerHost),
        expected: [...document.querySelectorAll('footer [data-footer-hidden="overflow"]')].map(
          (anchor) => anchor.dataset.footerPart,
        ),
      }));
      assert.deepEqual(placement.actual, placement.expected);
      if (proofItems && width === 240) {
        for (const [id, label, action] of [
          ["@plugins-pending", "Plugins changed, warning", "Restart now"],
          ["@updates", "Heinzelmännchen 0.2.0 is available, warning", "Update to 0.2.0"],
        ]) {
          assert.ok(placement.actual.includes(id), `${id} must move into More at ${width}px`);
          const trigger = popup.getByRole("button", { name: label, exact: true });
          await trigger.click();
          await page.getByRole("button", { name: action, exact: true }).waitFor({ state: "visible" });
          await trigger.focus();
          await page.keyboard.press("Escape");
        }
      }
      const box = await popup.boundingBox();
      assert.ok(
        box && box.x >= 0 && box.x + box.width <= width + 1 && box.y >= 0 && box.y + box.height <= height + 1,
        JSON.stringify({ width, popup: box }),
      );
      // A late contribution can grow its row before ResizeObserver delivers. Keep the whole list on-screen
      // during that same layout, rather than briefly extending down from an obsolete empty-pane measurement.
      const growth = await popup.evaluate((panel) => {
        const row = panel.querySelector("[data-footer-host]");
        if (!(row instanceof HTMLElement)) return null;
        const before = panel.getBoundingClientRect();
        const original = row.style.minHeight;
        row.style.minHeight = `${row.getBoundingClientRect().height + 48}px`;
        const after = panel.getBoundingClientRect().toJSON();
        row.style.minHeight = original;
        return { before: before.toJSON(), after };
      });
      assert.ok(growth, "Overflow must contain its relocated provider rows");
      assert.ok(
        growth.after.y >= 0 && growth.after.y + growth.after.height <= height + 1,
        `Growing overflow rows must remain contained before observer delivery: ${JSON.stringify({ width, growth })}`,
      );
      for (const part of hidden) assert.equal(await page.locator(`[data-footer-host="${part.id}"]`).count(), 1);
      await page.keyboard.press("Escape");
      // The first Escape belongs to a focused nested detail pane; the second closes its containing More list.
      if (await popup.isVisible()) await page.keyboard.press("Escape");
      await popup.waitFor({ state: "hidden" });
      await page.mouse.move(0, 0);
      await more.focus();
    };
    if (hidden.length) await inspectOverflow();
    else assert.equal(await more.count(), 0);
    samples.push({ width, visible: shown.map((part) => part.id), hidden: hidden.map((part) => part.id) });
    const changed = await page.evaluate(() =>
      [...window.footerProofNodes]
        .filter(([id, button]) => document.querySelector(`[data-footer-content="${id}"] button`) !== button)
        .map(([id, button]) => ({ id, originalConnected: button.isConnected })),
    );
    assert.deepEqual(changed, [], `Overflow must preserve mounted controls at ${width}px.`);
    assert.equal(
      await page.evaluate(() => window.footerSyntheticResizes),
      0,
      "Relocation must not simulate viewport changes.",
    );
    if (shots) await page.screenshot({ path: join(shots, `footer-${width}.png`) });
  }
  return samples;
}

// Input stays in stdin so the session fragment is never a command argument or a printed diagnostic.
if (process.argv[1]?.endsWith("/footer.mjs")) {
  // Or URL SCREENSHOT_DIR webkit, as the other drivers take them.
  let given = { url: process.argv[2], shots: process.argv[3] };
  if (!given.url) {
    let input = "";
    for await (const chunk of process.stdin) input += chunk;
    given = JSON.parse(input);
  }
  const { url, shots } = given;
  const inWebKit = process.argv[4] === "webkit";
  if (shots) mkdirSync(shots, { recursive: true });
  let browser;
  try {
    browser = await (inWebKit ? webkit : chromium).launch();
  } catch {
    browser = await chromium.launch({ channel: "chrome" });
  }
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, serviceWorkers: "block" });
    await addFooterProofItems(page);
    await page.goto(url);
    await page.locator('[data-footer-part="probe:status-0"]').waitFor();
    await page.locator('[data-footer-content="probe:local-time"] button').waitFor();
    const native = await verifyFooter(page, shots, true);
    await page.setViewportSize({ width: 1440, height: 900 });
    // Narrow-layout proof folds navigation by design; the existing layer probe starts with a docked player.
    await page.evaluate(() => localStorage.setItem("hz.nav.open", "true"));
    const layers = await verifyLayers(page, shots, !!shots);
    console.log(JSON.stringify({ native, layers, browser: browser.version() }));
  } finally {
    await browser.close();
  }
}
