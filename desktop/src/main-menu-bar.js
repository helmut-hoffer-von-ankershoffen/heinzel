// The menu bar item: its panel shows the workspace's quick entry and calendar (menu-bar.js); opening the chat or the
// calendar brings the product window back.
import { fileURLToPath } from "node:url";
import { BrowserWindow, Tray, app, globalShortcut, ipcMain, nativeImage, screen, session, shell } from "electron";
import { menuScript } from "./app-menu.js";
import { createMenuBar } from "./menu-bar.js";
import { settings } from "./main-services.js";
import { ctx, productWindows } from "./main-state.js";

const current = () => {
  try { return ctx.instance.currentConnection(); } catch { return null; }
};

function productWindow() {
  const window = ctx.instance.currentWindow();
  return window && !window.isDestroyed() && productWindows.has(window) ? window : null;
}

export function installMenuBar() {
  ctx.showProductWindow = () => {
    const window = productWindow();
    if (!window) return null;
    ctx.instance.focus();
    return window;
  };
  ctx.menuBar = createMenuBar({
    Tray, BrowserWindow, nativeImage, globalShortcut, screen, ipcMain, session, shell, app,
    iconPath: fileURLToPath(new URL("./menubar-iconTemplate.png", import.meta.url)),
    preloadPath: fileURLToPath(new URL("./menubar-preload.cjs", import.meta.url)),
    platform: process.platform,
    settings,
    connection: () => (ctx.stopping || ctx.quitting ? null : current()),
    openCalendar: () => {
      const window = ctx.showProductWindow();
      if (window) void window.webContents.executeJavaScript(menuScript("calendar")).catch(() => {});
    },
    openChat: (id) => {
      const connection = current(), window = ctx.showProductWindow();
      if (!connection || !window) return;
      const url = new URL("/heinzel", connection.origin);
      url.searchParams.set("chat", id);
      void window.webContents.loadURL(url.href).catch(() => {});
    },
    log: (event) => console.info(JSON.stringify({ event })),
  });
  ctx.menuBar.apply();
  app.on("will-quit", () => ctx.menuBar?.destroy());
}
