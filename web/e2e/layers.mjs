import { reportMediaFailure, watchMedia } from "./media-diagnostics.mjs";

// Real CSS hit testing over a live iframe. The local canvas stream avoids external playback/network requirements.

export async function verifyLayers(page, shots, screenshot) {
  const stream = {
    provider: "youtube",
    video: "tRsQsTMvPNg",
    frame_origin: "https://www.youtube-nocookie.com",
    embed_url: "https://www.youtube-nocookie.com/embed/tRsQsTMvPNg",
    watch_url: "https://www.youtube.com/watch?v=tRsQsTMvPNg",
  };
  const sound = {
    name: "layer-probe",
    title: "Layer probe",
    kind: "stream",
    stream,
    module: null,
    plugin: null,
    selected: true,
    effective: true,
    fade_seconds: 0,
  };
  await page.route("**/api/system/sound/list", (route) =>
    route.fulfill({
      json: {
        selected: sound.name,
        effective: sound.name,
        soundscapes: [sound],
        signals: {},
        volume: 50,
        follow_theme: false,
        mute_in_meetings: false,
        duck_while_typing: false,
      },
    }),
  );
  await page.route("https://www.youtube-nocookie.com/embed/**", (route) =>
    route.fulfill({
      contentType: "text/html",
      body: `<!doctype html><html><body style="margin:0"><video muted autoplay playsinline style="width:100%"></video><script>
    const canvas=document.createElement('canvas');canvas.width=320;canvas.height=180;
    const ctx=canvas.getContext('2d');let i=0;setInterval(()=>{ctx.fillStyle=i++%2?'#c06030':'#308090';ctx.fillRect(0,0,320,180)},40);
    const video=document.querySelector('video');video.srcObject=canvas.captureStream(25);video.play();
    addEventListener('message',()=>parent.postMessage(JSON.stringify({event:'onReady'}),new URL(document.referrer).origin));
    </script></body></html>`,
    }),
  );
  await page.route("**/api/system/ui/status**", (route) =>
    route.fulfill({
      json: [
        {
          id: "system:daemon",
          module: "system",
          plugin: null,
          order: 1,
          refresh: 60,
          slots: { footer: true },
          problem: null,
          item: {
            text: "Background service running",
            tone: "ok",
            icon: "bot",
            detail: [{ text: "Version 0.7.2", tone: "neutral" }],
          },
        },
      ],
    }),
  );
  await watchMedia(page);
  await page.reload();
  await page.getByRole("button", { name: "Choose a soundscape", exact: true }).click();
  await page
    .getByRole("dialog", { name: "Sound" })
    .getByRole("button", { name: "Play Layer probe", exact: true })
    .click();
  await page.keyboard.press("Escape");
  const card = page.getByRole("region", { name: "Layer probe player" });
  const iframe = card.locator("iframe");
  try {
    await iframe.waitFor();
  } catch (error) {
    await reportMediaFailure(page, "layer iframe");
    throw error;
  }
  await page.evaluate(() => {
    window.layerProofFrame = document.querySelector("[data-dock] iframe");
  });
  const frame = await (await iframe.elementHandle()).contentFrame();
  await frame.waitForFunction(() => document.querySelector("video")?.currentTime > 0.1);
  const before = await frame.locator("video").evaluate((video) => video.currentTime);
  // The application uses its main/nav scrollers. A browser must never scroll the whole shell and strand its
  // account menu above the viewport (the Linux runner reproduced scrollY=710 after starting docked playback).
  await page.evaluate(() => {
    const shell = document.querySelector("main").closest('[data-testid="app-shell"]');
    shell.scrollTop = 710;
    window.scrollTo(0, document.documentElement.scrollHeight);
  });
  await page.waitForFunction(
    () => scrollY === 0 && document.querySelector("main").closest('[data-testid="app-shell"]').scrollTop === 0,
    null,
    { timeout: 5000 },
  );
  const results = [];
  async function front(name, pane) {
    await pane.waitFor();
    // The layer assertion is about geometry and hit testing, so this wait reads layout and needs no painted frame. The
    // locator is read anew each time: a handle would keep measuring an element the footer has replaced.
    let recent = [];
    try {
      const deadline = Date.now() + 5000;
      let previous;
      let since = Date.now();
      for (;;) {
        const current = await pane.evaluate((element) => {
          const { x, y, width, height, right, bottom } = element.getBoundingClientRect();
          const inside = width > 0 && height > 0 && x >= 0 && y >= 0 && right <= innerWidth && bottom <= innerHeight;
          return { inside, rect: { x, y, width, height } };
        });
        const same =
          previous && Object.keys(current.rect).every((key) => Math.abs(current.rect[key] - previous[key]) < 0.5);
        if (!current.inside || !same) since = Date.now();
        previous = current.rect;
        recent = [...recent.slice(-4), current.rect];
        // Final positioning after content has settled, not a transient frame above the footer.
        if (current.inside && Date.now() - since >= 150) break;
        if (Date.now() > deadline) throw new Error("not stable");
        await new Promise((resolve) => setTimeout(resolve, 25));
      }
    } catch {
      const geometry = await pane.evaluate((element) => {
        const ancestors = [];
        let parent = element.parentElement;
        while (parent && ancestors.length < 8) {
          const style = getComputedStyle(parent);
          ancestors.push({
            tag: parent.tagName,
            classes: parent.className,
            rect: parent.getBoundingClientRect().toJSON(),
            scrollTop: parent.scrollTop,
            scrollHeight: parent.scrollHeight,
            clientHeight: parent.clientHeight,
            overflow: style.overflow,
            display: style.display,
            height: style.height,
          });
          parent = parent.parentElement;
        }
        return {
          pane: element.getBoundingClientRect().toJSON(),
          paneStyle: {
            top: getComputedStyle(element).top,
            maxHeight: getComputedStyle(element).maxHeight,
          },
          trigger: document.querySelector("footer")?.getBoundingClientRect().toJSON(),
          ancestors,
          viewport: { width: innerWidth, height: innerHeight },
          scroll: { x: scrollX, y: scrollY },
        };
      });
      if (screenshot) await page.screenshot({ path: `${shots}/${name}-unstable.png` });
      throw new Error(
        `${name}: pane must fit the viewport before overlap is tested: ${JSON.stringify({ ...geometry, recent })}`,
      );
    }
    // Measure, reposition and hit-test in one browser evaluation. Changing a docked card's width would resize its
    // reserved sidebar slot and invalidate a previously captured pane rectangle on the next observer callback.
    const result = await pane.evaluate((element) => {
      const media = document.querySelector("[data-dock]");
      const frame = media.querySelector("iframe");
      const box = element.getBoundingClientRect(),
        card = media.getBoundingClientRect(),
        picture = frame.getBoundingClientRect();
      const point = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
      Object.assign(media.style, {
        left: `${point.x - picture.width / 2 - (picture.x - card.x)}px`,
        top: `${point.y - picture.height / 2 - (picture.y - card.y)}px`,
        bottom: "auto",
      });
      const after = frame.getBoundingClientRect(),
        hit = document.elementFromPoint(point.x, point.y);
      const overlaps = point.x >= after.x && point.x <= after.right && point.y >= after.y && point.y <= after.bottom;
      return {
        visible: element.contains(hit),
        overlaps,
        point,
        pane: box.toJSON(),
        picture: after.toJSON(),
        viewport: { width: innerWidth, height: innerHeight },
        hit: hit?.tagName,
      };
    });
    if (!result.visible || !result.overlaps) {
      if (screenshot) await page.screenshot({ path: `${shots}/layers-failure.png` });
      throw new Error(`${name}: overlapping picture must remain below the visible pane: ${JSON.stringify(result)}`);
    }
    results.push(name);
    if (screenshot) await page.screenshot({ path: `${shots}/layers-${name}.png` });
  }
  // What a click opens takes the focus, and Escape gives it back to the button: WebKit focuses no clicked button itself.
  async function holds(name, element, what) {
    await page
      .waitForFunction((node) => node.contains(document.activeElement), await element.elementHandle(), {
        timeout: 5000,
      })
      .catch(async () => {
        const focus = await page.evaluate(() => document.activeElement?.outerHTML.slice(0, 160));
        throw new Error(`${name}: ${what} must have the focus, not ${focus}`);
      });
  }
  async function closes(name, trigger, pane) {
    await holds(name, pane, "what the click opened");
    await page.keyboard.press("Escape");
    await pane.waitFor({ state: "hidden" });
    await holds(name, trigger, "the button after Escape");
    await page.mouse.move(0, 0);
    await park();
  }
  const aside = page.locator("aside").first();
  async function park() {
    await card.evaluate((element) => Object.assign(element.style, { left: "600px", top: "80px", bottom: "auto" }));
  }
  for (const mode of ["docked", "floating"]) {
    if (mode === "floating") await page.getByRole("button", { name: "Pop the player out of the sidebar" }).click();
    await park();
    const profile = aside.locator('button[aria-haspopup="menu"]');
    await profile.click();
    await front(`${mode}-account`, page.getByRole("menu"));
    await closes(`${mode}-account`, profile, page.getByRole("menu"));
    // Open options through the visible speaker. The picker now owns Play/Pause, so the speaker always opens it.
    const speaker = page.getByRole("button", { name: "Choose a soundscape", exact: true });
    await speaker.click();
    await front(`${mode}-audio`, page.getByRole("dialog", { name: "Sound", exact: true }));
    await closes(`${mode}-audio`, speaker, page.getByRole("dialog", { name: "Sound", exact: true }));
    const changelogResponse =
      mode === "docked"
        ? page.waitForResponse((response) => {
            const url = new URL(response.url());
            return (
              url.pathname === "/api/system/changelog/news" &&
              url.searchParams.get("newer") === "false" &&
              response.request().method() === "GET"
            );
          })
        : Promise.resolve();
    const version = page.getByRole("contentinfo").locator("button").first();
    await version.click();
    const versionPane = page.getByRole("region", { name: /^v\d/ });
    const response = await changelogResponse;
    await response?.finished();
    await versionPane.locator('[aria-busy="false"]').waitFor();
    const about = versionPane.getByRole("region", { name: "About Heinzelmännchen" });
    const tagline = about.locator("p");
    const taglineLayout = await tagline.evaluate((element) => {
      const rect = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      const spans = Array.from(element.querySelectorAll("span"), (span) => {
        const range = document.createRange();
        range.selectNodeContents(span);
        const box = span.getBoundingClientRect();
        return {
          text: span.textContent,
          lines: range.getClientRects().length,
          width: box.width,
          height: box.height,
          display: getComputedStyle(span).display,
        };
      });
      return {
        lines: spans.reduce((total, span) => total + span.lines, 0),
        width: rect.width,
        font: style.font,
        spans,
      };
    });
    if (taglineLayout.lines !== 2)
      throw new Error(`Version tagline should occupy two lines, found ${JSON.stringify(taglineLayout)}`);
    await front(`${mode}-version`, versionPane);
    await tagline.click(); // on plain text, which can hold no focus: the pane keeps it
    await closes(`${mode}-version`, version, versionPane);
    const daemon = page.getByRole("button", { name: "Background service running, OK" });
    const service = page.getByRole("region", { name: "Background service running" });
    await daemon.click();
    await front(`${mode}-daemon`, service);
    await closes(`${mode}-daemon`, daemon, service);
    const settings = page.getByRole("dialog", { name: "Settings", exact: true });
    await page.keyboard.press("ControlOrMeta+,");
    await front(`${mode}-settings`, settings);
    await closes(`${mode}-settings`, daemon, settings);
  }
  // CI found the account anchor near the upper edge. A popup must flip/clamp rather than assume room above it;
  // also exercise a genuinely short viewport, keeping the same playing iframe under the menu.
  const accountTrigger = aside.locator('button[aria-haspopup="menu"]');
  const previousStyle = await accountTrigger.evaluate((element) => element.parentElement.style.cssText);
  for (const height of [900, 360]) {
    await page.setViewportSize({ width: 1440, height });
    await accountTrigger.evaluate((element) =>
      Object.assign(element.parentElement.style, { position: "fixed", top: "80px", left: "8px", width: "240px" }),
    );
    await park();
    await accountTrigger.click();
    await front(`account-upper-anchor-${height}`, page.getByRole("menu"));
    await page.keyboard.press("Escape");
  }
  await accountTrigger.evaluate((element, original) => {
    element.parentElement.style.cssText = original;
  }, previousStyle);
  await page.setViewportSize({ width: 1440, height: 900 });
  await park();
  await page.getByRole("button", { name: "Dock the player in the sidebar" }).click();
  await page.getByRole("button", { name: "Collapse navigation" }).click();
  await page.waitForFunction(
    () => {
      const sidebar = document.querySelector("aside");
      return sidebar && sidebar.getBoundingClientRect().width <= 57;
    },
    undefined,
    { timeout: 5000 },
  );
  const account = aside.locator('button[aria-haspopup="menu"]');
  await account.waitFor();
  const layout = await account.evaluate((element) => {
    const cluster = element.parentElement,
      bounds = cluster.getBoundingClientRect();
    const controls = [...cluster.querySelectorAll(":scope > button, :scope > div > button")];
    return {
      allBelowDivider: controls.every((control) => control.getBoundingClientRect().top >= bounds.top),
      allInside: controls.every((control) => control.getBoundingClientRect().bottom <= bounds.bottom),
      profileLast: element === cluster.lastElementChild,
      initial: element.textContent.trim(),
    };
  });
  if (!layout.allBelowDivider || !layout.allInside || !layout.profileLast || !layout.initial)
    throw new Error(`Compact controls overflow: ${JSON.stringify(layout)}`);
  const compactLayouts = [{ width: 1440, ...layout }];
  // Below 480 px phones have the bar at the bottom instead (phone-bar.mjs): this rail is taken away there.
  for (const width of [768, 480]) {
    await page.setViewportSize({ width, height: 900 });
    const bounded = await account.evaluate((element) => {
      const cluster = element.parentElement,
        bounds = cluster.getBoundingClientRect();
      return [...cluster.querySelectorAll(":scope > button, :scope > div > button")].every((control) => {
        const box = control.getBoundingClientRect();
        return (
          box.top >= bounds.top &&
          box.bottom <= bounds.bottom &&
          box.bottom <= innerHeight &&
          box.left >= 0 &&
          box.right <= innerWidth
        );
      });
    });
    if (!bounded) throw new Error(`Compact controls outside ${width}px viewport`);
    compactLayouts.push({ width, bounded });
    if (screenshot) await page.screenshot({ path: `${shots}/layers-collapsed-${width}.png` });
  }
  // Narrower is a phone: no rail, and the picture plays on in the same frame.
  await page.setViewportSize({ width: 390, height: 900 });
  await account.waitFor({ state: "detached" });
  compactLayouts.push({ width: 390, rail: false });
  if (screenshot) await page.screenshot({ path: `${shots}/layers-phone-390.png` });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole("button", { name: "Expand navigation" }).click();
  await page.waitForFunction(() => window.layerProofFrame === document.querySelector("[data-dock] iframe"));
  await frame.waitForFunction((before) => document.querySelector("video").currentTime > before + 0.1, before);
  return {
    panes: results,
    layout,
    compactLayouts,
    sameFrame: await page.evaluate(() => window.layerProofFrame === document.querySelector("[data-dock] iframe")),
    playbackAdvanced: true,
  };
}
