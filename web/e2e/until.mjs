// Poll from Node until an asynchronous check holds. page.waitForFunction cannot do this: it takes the promise an async
// predicate returns as a truthy result and stops after one call, whatever the promise resolves to.
//
// WebKit can answer a page.evaluate with "TypeError: Internal error" while the page under it changes documents or
// contexts (main run 49679276519: pwa-reconnect.mjs polling localStorage right after opening the pairing link). That is
// no answer about the app: the check is asked again, inside the same deadline, and each such error is logged so a page
// that only ever answers this way still shows why it timed out. Every other error still ends the poll at once.
export const WEBKIT_INTERNAL = /\bevaluate(?:All|Handle)?: TypeError: Internal error\b/;

export async function until(check, { timeout = 30_000, interval = 100, message, log = console.error }) {
  const deadline = Date.now() + timeout;
  let transient;
  for (;;) {
    let value;
    try {
      value = await check();
    } catch (error) {
      if (!WEBKIT_INTERNAL.test(String(error?.message ?? error))) throw error;
      transient = error;
      log(`until: asked again after a transient WebKit error (${message}): ${error.message}`);
    }
    if (value) return value;
    if (Date.now() > deadline) throw new Error(message, transient ? { cause: transient } : undefined);
    await new Promise((resolve) => setTimeout(resolve, interval));
  }
}
