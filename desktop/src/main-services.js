// The in-process services: settings, the mini browser, the media player, the agent bridge and the owned service.
import path from "node:path";
import { BrowserWindow, ShareMenu, WebContentsView, app, dialog, nativeImage, session, shell } from "electron";
import { createBrowserAgent } from "./browser-agent.js";
import { createBrowserBridge, newBridgeToken } from "./browser-bridge.js";
import { askConsent, createCookieImport, websiteCookies, withCookieImport } from "./cookie-import.js";
import { lifecycle } from "./connection.js";
import { createMediaPlayer } from "./media-player.js";
import { createMcpOwner } from "./mcp-owner.js";
import { createMiniBrowser, deviceDialog, smallFavicon } from "./mini-browser.js";
import { createOwnedCli, developmentCli, installedCli } from "./owned-cli.js";
import { createSelfHeal } from "./self-heal.js";
import { createSettingsStore } from "./settings-store.js";
import { activations, ctx, windows } from "./main-state.js";

// Settings > Browser > "Open links in the built-in browser": a setting of the app itself, live and kept across restarts.
export const settings = () => (ctx.settingsStore ??= createSettingsStore({ file: path.join(app.getPath("userData"), "settings.json") }));

/** Runtime metadata for the packaged picker and the owned local About dialog. */
export function applicationInfo() {
  const platform = { darwin: "macOS", win32: "Windows", linux: "Linux" }[process.platform] ?? process.platform;
  const executable = app.getPath("exe");
  return {
    type: "Electron",
    version: app.getVersion(),
    path: !app.isPackaged ? app.getAppPath()
      : process.platform === "darwin" ? path.resolve(executable, "..", "..", "..") : executable,
    operatingSystem: [platform, process.getSystemVersion()].filter(Boolean).join(" "),
  };
}

export function createServices() {
  ctx.miniBrowser = createMiniBrowser({
    windows,
    fromWebContents: (contents) => BrowserWindow.fromWebContents(contents),
    connection: () => (ctx.stopping || ctx.quitting ? null : ctx.instance.currentConnection()),
    createSession: (partition, options) => session.fromPartition(partition, options),
    createView: (options) => new WebContentsView(options),
    // The person picks the device or cancels; nothing is granted without that choice.
    chooseDevice: async ({ window, host, devices }) => {
      const { response } = await dialog.showMessageBox(window, deviceDialog({ host, devices }));
      return devices[response]?.id ?? null;
    },
    // "Open in browser" needs the person's click in that window and shares its external-link rate limit.
    openExternal: (url, window) => activations.get(window.webContents)?.open(url) ?? false,
    // Downloads go to the person's Downloads folder; "Show in Finder" reveals the file and never opens it.
    downloadsDirectory: () => app.getPath("downloads"),
    revealFile: (file) => shell.showItemInFolder(file),
    // A page's icon becomes a 32-pixel PNG: small enough for a tab, a bookmark and the navigation.
    faviconImage: (buffer) => smallFavicon(buffer, (bytes) => nativeImage.createFromBuffer(bytes)),
    // A tab's navigator.share (ADR 0140): the macOS share menu at the pointer, for one checked address and nothing else.
    // The menu says only that it closed, not whether a service was picked: the page's share resolves either way.
    showShare: ({ window, url }) => new Promise((resolve) => {
      new ShareMenu({ urls: [url] }).popup({ window, callback: () => resolve() });
    }),
    // "Open in Safari": the app the system opens https links with (macOS and Windows), with its icon at 32 pixels.
    externalBrowser: async () => {
      if (process.platform !== "darwin" && process.platform !== "win32") return null;
      const { name, icon } = await app.getApplicationInfoForProtocol("https://example.com/");
      return { name, icon: icon?.isEmpty() ? null : icon?.resize({ width: 32, height: 32, quality: "best" }).toDataURL() };
    },
  });
  // The media player's embed shares the sidebar browser's website partition, so one sign-in counts in both.
  ctx.mediaPlayer = createMediaPlayer({
    windows,
    fromWebContents: (contents) => BrowserWindow.fromWebContents(contents),
    connection: () => (ctx.stopping || ctx.quitting ? null : ctx.instance.currentConnection()),
    // The player hands its page, so Clear browsing data blanks and restores the YouTube player too.
    lease: (page) => ctx.miniBrowser.lease(page),
    createView: (options) => new WebContentsView(options),
    openExternal: (url) => shell.openExternal(url),
  });
  // Agents drive their own tabs through the daemon (ADR 0162): one socket to the local service, and an engine that only
  // ever gets guests of the browser's tab table.
  const ownedWindows = () => BrowserWindow.getAllWindows().filter((window) => windows.has(window) && !window.isDestroyed());
  // Known to this process and to the service it starts, and to no window: the product page holds the session token only.
  ctx.bridgeToken = newBridgeToken();
  ctx.browserBridge = createBrowserBridge({
    connection: () => (ctx.stopping || ctx.quitting ? null : ctx.instance.currentConnection()),
    token: ctx.bridgeToken,
    engine: withCookieImport(createBrowserAgent({
      tabs: ctx.miniBrowser.agents,
      window: () => {
        const focused = BrowserWindow.getFocusedWindow();
        return focused && windows.has(focused) && !focused.isDestroyed() ? focused : ownedWindows()[0] ?? null;
      },
    }),
    // The person's imported Chrome sign-ins (ADR 0173) leave the website partition only, never the product's session,
    // and only under a grant from this native dialog, which no hz process, script or web page can answer.
    createCookieImport({
      cookies: () => websiteCookies(session),
      ask: (options, seconds) => {
        const focused = BrowserWindow.getFocusedWindow();
        const window = focused && windows.has(focused) && !focused.isDestroyed() ? focused : ownedWindows()[0] ?? null;
        return askConsent({ app, dialog, window, options, seconds });
      },
    })),
    listen: ctx.miniBrowser.agents.listen,
  });
  ctx.managedMac = app.isPackaged && process.platform === "darwin";
  // The background repair (`hz system doctor heal`) at start and every 5 minutes: only the packaged Mac app watches.
  ctx.selfHeal = createSelfHeal({ executable: installedCli });
  if (ctx.managedMac) ctx.selfHeal.start();
  ctx.ownedCli = createOwnedCli({ executable: app.isPackaged ? installedCli : () => developmentCli(), bridgeToken: ctx.bridgeToken, probe: (connection) => ctx.probeLocal ? ctx.probeLocal(connection) : lifecycle(connection), probeContext: () => ctx.foreground === false ? null : ctx.probeEpoch ?? 0, env: { HZ_CALLER: "desktop-app" } });
  // The one owner of the app's MCP server (ADR 0175): the CLI it runs is the app's choice, never a page's.
  ctx.mcpOwner = createMcpOwner({
    profileRoot: () => path.join(app.getPath("userData"), "mcp-owner"),
    executable: app.isPackaged ? installedCli : () => developmentCli(),
  });
}
