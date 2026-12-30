import { scaled } from "./timing.mjs";

/** Wait until everything that ends by itself has ended; what turns while something runs never does. */
export async function endsMoving(page) {
  await page.waitForFunction(
    () =>
      document
        .getAnimations()
        .filter((one) => one.effect?.getComputedTiming().endTime !== Number.POSITIVE_INFINITY)
        .every((one) => !one.pending && ["finished", "idle"].includes(one.playState)),
    undefined,
    { timeout: scaled(15_000) },
  );
}

/**
 * What `look` (it runs in the page) finds while nothing on the page moves.
 *
 * A look at the colours takes a moment, and something may begin to fade in it: where a window closes, the pointer rests
 * on what was below, and the browser tells the page so a little later. Half faded in, any words are too pale. So a look
 * in which something began to move does not count, whatever it found, and the page is looked at again once it rests.
 */
export async function foundAtRest(page, look) {
  await page.evaluate(() => {
    if (window.__moves !== undefined) return;
    window.__moves = 0;
    for (const begins of ["transitionrun", "animationstart"])
      document.addEventListener(begins, () => (window.__moves += 1), true);
  });
  const until = Date.now() + scaled(15_000);
  for (;;) {
    const before = await page.evaluate(() => window.__moves); // first: what begins while it comes to rest counts too
    await endsMoving(page);
    const found = await page.evaluate(look);
    // A frame later: what the look itself held up has begun by then.
    const after = await page.evaluate(
      () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done(window.__moves)))),
    );
    if (after === before) return found;
    if (Date.now() > until) throw new Error("the page never rests: something on it begins to move again and again");
  }
}
