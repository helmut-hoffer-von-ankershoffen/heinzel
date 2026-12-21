// Navigation that survives a brief connection failure while a just-started local server settles under CI load.
export const TRANSIENT = /net::ERR_(?:CONNECTION_(?:REFUSED|RESET|CLOSED)|EMPTY_RESPONSE|NETWORK_CHANGED)\b/;

/** The `net::ERR_*` code of a Playwright navigation error, or "". The raw message holds the URL and is never emitted. */
export function netCode(error) {
  return (error instanceof Error ? error.message : "").match(/net::ERR_[A-Z_]+/)?.[0] ?? "";
}

/** `page.goto` retried (up to `attempts` times, `delayMs` apart) only for a transient connection failure. */
export async function gotoWithRetry(page, href, options, { attempts = 3, delayMs = 500 } = {}) {
  for (let attempt = 1; ; attempt++) {
    try {
      return await page.goto(href, options);
    } catch (error) {
      if (attempt >= attempts || !TRANSIENT.test(netCode(error))) throw error;
      await new Promise((resolve) => setTimeout(resolve, delayMs));
    }
  }
}
