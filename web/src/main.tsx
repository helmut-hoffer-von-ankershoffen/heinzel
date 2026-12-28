import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App, askFirstScreen } from "@/App";
import { dropStaleDevice, dropStaleSession, followSessions, pairDevice } from "@/api/device";
import { adoptToken, deviceToken, followTokenLinks, sessionToken } from "@/api/token";
import { startWithoutKeptTheme } from "@/layout/keptTheme";
import { MenuBarSurface, menuBarMode, menuBarSurface } from "@/layout/MenuBarCalendar";
import { applyTheme, followSystem } from "@/layout/theme";
import { grabStrips } from "@/lib/grabStrips";
import { expireDrafts } from "@/lib/keptDrafts";
import { focusPressedButtons } from "@/lib/pressFocus";
import { steadyPress } from "@/lib/steadyPress";
import { captureInstallPrompt } from "@/pwa/install";
import { registerServiceWorker } from "@/pwa/register";
import { askEarly } from "@/splash/Splash";
import { splash } from "@/splash/store";
import "./index.css";
// The offline page's retry (public/boot-retry.js), bundled here rather than as its own <script> in index.html: the
// HTML's scripts are the frontend identity a verified update checks, and only hashed /assets/ files belong to it.
import "../public/boot-retry.js";

grabStrips(); // a card with several pages turns when the mouse pulls it
focusPressedButtons(); // before any handler of the app: a pressed button has the focus in WebKit too
steadyPress(); // no button of a question takes a press meant for what stood there a moment ago
expireDrafts(); // what was kept for longer than a day goes, whichever chat it was in

// The menu bar panels load only their surface (the calendar, or the quick entry and calendar): no pairing, service worker or boot retry of its own; the app
// window owns those.
const surface = menuBarSurface();
if (surface) {
  // The Mac panel names its own mode (it follows macOS) and wants an opaque page; the Electron panel keeps its material.
  const mode = surface === "calendar" ? menuBarMode() : null;
  applyTheme(mode ?? undefined);
  // The Mac window keeps its page and loads it again with a fresh token: only the fragment changes, so reload here.
  followTokenLinks();
  adoptToken();
  // The app's splash never belongs to the panel.
  document.getElementById("splash")?.remove();
  const background = surface === "calendar" ? "var(--color-background)" : "transparent";
  document.documentElement.style.background = background;
  document.body.style.background = background;
  const mount = document.getElementById("root");
  if (mount)
    createRoot(mount).render(
      <StrictMode>
        <MenuBarSurface surface={surface} />
      </StrictMode>,
    );
} else {
  await startApp();
}

async function startApp() {
  // If the app has not mounted after a while (hz went away while it started), retry with backoff and reload once hz
  // answers, like the offline page.
  (globalThis as { hzBootRetry?: { start: (mode: string) => void } }).hzBootRetry?.start("watch");

  applyTheme();
  followSystem();
  captureInstallPrompt(); // before the browser fires it, so "Install app" can offer it later
  window.addEventListener("load", () => void registerServiceWorker());
  // A new `#token=…` (e.g. after `hz ui` restarted) replaces the stored one and starts the app afresh. Registered before
  // anything awaits, so a link arriving meanwhile is not missed.
  followTokenLinks();
  let session = adoptToken();
  // With the link `hz ui` opened, pair this browser once, so the app reopens from the Dock without one (ADR 0046); the
  // splash says "Signing you in…" meanwhile.
  splash.send({ type: "pairing" });
  await dropStaleSession(); // a window that outlived `hz ui` carries a dead session token: use the device token instead
  session = sessionToken();
  void dropStaleDevice()
    .then(() => pairDevice())
    .finally(() => splash.send({ type: "paired" }));
  followSessions();
  const hasToken = session !== null || deviceToken() !== null;
  if (hasToken) {
    askEarly();
    await new Promise((sent) => setTimeout(sent)); // it goes first: hz answers in turn, and the start picture waits for it
    askFirstScreen();
  }
  const root = document.getElementById("root");
  if (root) {
    const onUncaughtError = (error: unknown) => {
      reportError(error); // as React does by itself
      startWithoutKeptTheme();
    };
    createRoot(root, { onUncaughtError }).render(
      <StrictMode>
        <App hasToken={hasToken} />
      </StrictMode>,
    );
  }
}
