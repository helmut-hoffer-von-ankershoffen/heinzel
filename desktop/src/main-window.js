// The product window: its session, permissions, audio, link guards and what happens when it closes.
import { albumSurface, createAlbumSurface } from "./album-surface.js";
import { randomUUID } from "node:crypto";
import path from "node:path";
import { installWorkspaceFilm } from "./album-transport.js";
import { isOwnedMainFrame } from "./public-media.js";
import { release } from "node:os";
import { fileURLToPath } from "node:url";
import { BrowserWindow, WebContentsView, app, dialog, session, shell, webContents } from "electron";
import { menuScript } from "./app-menu.js";
import { lifecycle } from "./connection.js";
import { attachClientHeader, machineName } from "./client-identity.js";
import { createInstanceLifecycle } from "./instance-lifecycle.js";
import { createNativePermissions } from "./native-permissions.js";
import { guardUiNavigation, openProductUi } from "./ui-navigation.js";
import { verifyWorkspaceRenderer } from "./workspace-attachment.js";
import { windowOptions } from "./window-options.js";
import { dockPolicy } from "./menu-bar.js";
import { createWorkspaceAudio, systemAudioAvailable } from "./workspace-audio.js";
import { showConnection } from "./main-picker.js";
import { settings } from "./main-services.js";
import { activations, ctx, productWindows, windows } from "./main-state.js";

function showDock() {
  if (process.platform === "darwin") void app.dock?.show();
}

export function createWindowLifecycle() {
  return createInstanceLifecycle({
    app,
    parseConnection: () => null,
    focusWindow: (window) => {
      if (!window.isVisible()) window.show();
      showDock();
      window.focus();
    },
    createWindow: (connection, superseded) => openProductUi({
      connection,
      lifecycle: async (target) => {
        const state = await lifecycle(target);
        if (!target.remote) ctx.localBackendVersion = state.version;
        return state;
      },
      cancelled: () => ctx.stopping || ctx.quitting || superseded?.(),
      verifyRenderer: verifyWorkspaceRenderer,
      createWindow: async () => {
        const workspaceSession = session.fromPartition(`workspace-${randomUUID()}`);
        if (!connection.remote) await workspaceSession.setProxy({ mode: "direct" });
        attachClientHeader(workspaceSession, connection.origin, () => ({
          appVersion: app.getVersion(), backendVersion: ctx.localBackendVersion, machine: machineName(),
        }));
        if (!connection.remote) {
          const current = () => ctx.instance.currentWindow()?.webContents;
          const admitted = (sender, senderFrame) => sender?.session === workspaceSession &&
            !ctx.stopping && !ctx.quitting && isOwnedMainFrame({ sender, senderFrame }, {
              windows: productWindows, fromWebContents: contents => BrowserWindow.fromWebContents(contents),
              connection: () => ctx.instance.currentConnection(),
            });
          installWorkspaceFilm(workspaceSession, current, admitted, path.join(app.getPath("userData"), "album-cache"),
            (id, frame) => albumSurface(ctx.instance.currentWindow())?.ownsMedia(id, frame));
        }
        return new BrowserWindow({
        ...windowOptions(process.platform),
        webPreferences: {
          preload: fileURLToPath(new URL(connection.remote ? "./workspace-remote-preload.cjs" : "./preload.cjs", import.meta.url)),
          session: workspaceSession,
          contextIsolation: true,
          nodeIntegration: false,
          sandbox: true,
          webviewTag: false,
        },
        });
      },
      prepareWindow: (window, server) => {
        if (server?.version) ctx.windowVersions.set(window, server.version);
        productWindows.add(window);
        if (!connection.remote) window.webContents.setUserAgent(`${window.webContents.getUserAgent()} HeinzelAlbum/1`);
        const workspaceSession = window.webContents.session;
        // With the menu bar item on, closing the window keeps the workspace running behind the item, without a
        // Dock icon; Quit still closes everything.
        window.on("close", (event) => {
          if (ctx.quitting || ctx.stopping || ctx.switching || !ctx.menuBar?.shown() || window !== ctx.instance.currentWindow()) return;
          event.preventDefault();
          window.hide();
          if (process.platform === "darwin" && dockPolicy({ trayShown: true, windowVisible: false }) === "hide") app.dock?.hide();
        });
        // The page holds its unload while a press is not saved yet. Once Quit has hidden the windows, that would leave
        // the app running without one, so the unload goes through.
        window.webContents.on("will-prevent-unload", (event) => { if (ctx.quitting) event.preventDefault(); });
        window.on("closed", () => {
          void workspaceSession.clearStorageData().catch(() => {});
          void workspaceSession.clearCache().catch(() => {});
          if (!ctx.switching && !ctx.startingProductWindow && !ctx.pickerLoading && !ctx.quitting && !ctx.picker?.isVisible()) app.quit();
        });
        const recover = () => {
          if (ctx.switching || ctx.stopping || ctx.quitting || window !== ctx.instance.currentWindow()) return;
          ctx.rendererFailed = true; ctx.monitor?.select(null);
          ctx.workspaceController?.failed(connection, new Error("Workspace unavailable"));
          showConnection();
        };
        window.webContents.on("did-fail-load", (_event, code, _description, _url, mainFrame) => {
          if (mainFrame && code !== -3) recover();
        });
        window.webContents.on("render-process-gone", recover);
        if (connection.remote) {
          workspaceSession.setPermissionCheckHandler(() => false);
          workspaceSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
          guardUiNavigation(window.webContents, connection, (url) => shell.openExternal(url));
          return;
        }
        if (!superseded) windows.add(window);
        const windowPermissions = createNativePermissions({
          windows,
          fromWebContents: (contents) => BrowserWindow.fromWebContents(contents),
          connection: () => (ctx.stopping || ctx.quitting ? null : ctx.instance.currentConnection()),
          prompt: (owner, options) => dialog.showMessageBox(owner, options),
        });

        const audio = createWorkspaceAudio({
          windows,
          fromWebContents: (contents) => BrowserWindow.fromWebContents(contents),
          fromFrame: (frame) => frame ? webContents.fromFrame(frame) : null,
          connection: () => (ctx.stopping || ctx.quitting ? null : ctx.instance.currentConnection()),
          prompt: (owner, options) => dialog.showMessageBox(owner, options),
          system: systemAudioAvailable(process.platform, release()),
        });
        ctx.windowCapabilities.set(window, { permissions: windowPermissions, audio });
        if (!superseded) { ctx.workspaceAudio = audio; ctx.permissions = windowPermissions; }
        window.webContents.session.setPermissionCheckHandler((contents, permission, origin, details) =>
          permission === "display-capture" ? audio.check(contents, permission, origin, details) :
            windowPermissions.check(contents, permission, origin, details));
        window.webContents.session.setPermissionRequestHandler((contents, permission, callback, details) =>
          permission === "display-capture" ? audio.request(contents, permission, callback, details) :
            windowPermissions.request(contents, permission, callback, details));
        window.webContents.session.setDisplayMediaRequestHandler(audio.display);
        window.webContents.on("did-start-navigation", windowPermissions.navigation);
        window.webContents.on("did-start-navigation", audio.navigation);
        window.webContents.on("render-process-gone", audio.revoke);
        window.webContents.on("destroyed", audio.revoke);
        window.on("blur", audio.revoke);
        // Full screen hides the traffic lights; the web then gives their inset back to the title bar row.
        window.on("enter-full-screen", () => window.webContents.send("hz:fullscreen", true));
        window.on("leave-full-screen", () => window.webContents.send("hz:fullscreen", false));
        const albumPane = createAlbumSurface({ window,
          createView: options => new WebContentsView(options), openExternal: url => shell.openExternal(url, { activate: true }) });
        activations.set(window.webContents, guardUiNavigation(window.webContents, connection, (url) => shell.openExternal(url), {
          albumWindow: albumPane.opening,
          browserOn: () => settings().get("linksInBrowser"),
          browser: async (url) => {
            await ctx.miniBrowser.openLink(window, url);
            // Show the panel on the new tab: the page opens it without toggling it shut.
            if (!window.isDestroyed()) void window.webContents.executeJavaScript(menuScript("browser-show")).catch(() => {});
          },
        }));
        window.on("closed", () => { audio.revoke(); windowPermissions.revoke(); });
      },
    }),
  });
}
