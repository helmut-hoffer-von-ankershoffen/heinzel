// Both browsers the lanes use must launch in the image before it is pushed (.github/browser-image/Dockerfile).
import { chromium, webkit } from "playwright-core";

for (const engine of [chromium, webkit]) {
  const browser = await engine.launch();
  await browser.close();
  console.log(`smoke: ${engine.name()} launches`);
}
