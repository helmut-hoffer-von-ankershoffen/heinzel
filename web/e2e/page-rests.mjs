import { scaled } from "./timing.mjs";

/**
 * Wait until a page that was just opened stands: nothing on it is still read, and it has kept its height for a moment.
 *
 * What a Heinzel has in mind is read last and stands above most of what can be pressed on its page. When it comes, the
 * buttons below move by more than their own height, and a press that has begun ends beside its button: nothing happens,
 * and the walk waits for what never comes.
 */
export async function pageRests(page) {
  await page.waitForFunction(
    () => {
      const words = (one) => (one.getAttribute("aria-label") ?? one.textContent ?? "").trim();
      const reads = [...document.querySelectorAll('[role="status"]')].some((one) => words(one) === "Loading…");
      const height = document.documentElement.scrollHeight;
      if (reads || !document.querySelector("h1, h2") || height !== window.__restsAt) {
        window.__restsAt = height;
        window.__restsSince = performance.now();
      }
      return performance.now() - window.__restsSince >= 200;
    },
    undefined,
    { timeout: scaled(15_000) },
  );
}
