// The menu bar item (Tray) and its panel: the web page `?surface=menubar` (the shared quick entry and calendar)
// in a small frameless window under the icon. Electron's pieces are passed in, so tests drive it without Electron.

export const PANEL_WIDTH = 380;
export const PANEL_MIN_HEIGHT = 120;
export const PANEL_MAX_HEIGHT = 640;
export const SHORTCUT = "Alt+Space";
const SESSION_ID = /^[A-Za-z0-9_-]{1,128}$/;

/** The Dock icon follows the window while the menu bar item is on: closing it leaves the app as an accessory. */
export function dockPolicy({ trayShown, windowVisible }) {
  return trayShown && !windowVisible ? "hide" : "show";
}

/** The panel page of a workspace connection, with its session in the fragment, never in the query. */
export function panelUrl(connection) {
  if (!connection?.origin || typeof connection.token !== "string" || !/^[A-Za-z0-9_-]{32,}$/.test(connection.token))
    return null;
  const url = new URL("/", connection.origin);
  url.searchParams.set("surface", "menubar");
  url.hash = `token=${connection.token}`;
  return url.href;
}

/** Whether `url` is exactly the panel page (fragment aside). */
export function isPanelUrl(url, connection) {
  const expected = panelUrl(connection);
  if (!expected) return false;
  try {
    const a = new URL(url), b = new URL(expected);
    a.hash = ""; b.hash = "";
    return a.href === b.href;
  } catch {
    return false;
  }
}

/** Centred under the icon, kept inside the display's work area. */
export function panelBounds(trayBounds, workArea, height) {
  const h = Math.min(PANEL_MAX_HEIGHT, Math.max(PANEL_MIN_HEIGHT, Math.round(height)));
  const centred = Math.round(trayBounds.x + trayBounds.width / 2 - PANEL_WIDTH / 2);
  const x = Math.min(Math.max(centred, workArea.x + 8), workArea.x + workArea.width - PANEL_WIDTH - 8);
  const below = trayBounds.y + trayBounds.height + 4;
  // A bottom task bar (Windows) puts the icon below the work area: open the panel above it.
  const y = below + h <= workArea.y + workArea.height ? below : Math.max(workArea.y, trayBounds.y - h - 4);
  return { x, y, width: PANEL_WIDTH, height: h };
}

/** What a panel message asks for, or null when it is not a well-formed request. */
export function panelRequest(message) {
  if (!message || typeof message !== "object") return null;
  switch (message.type) {
    case "ready": case "close": case "open-calendar": return { type: message.type };
    case "height":
      return Number.isFinite(message.value) && message.value > 0 ? { type: "height", value: message.value } : null;
    case "open-chat":
      return typeof message.session === "string" && SESSION_ID.test(message.session)
        ? { type: "open-chat", session: message.session } : null;
    default: return null;
  }
}

export function createMenuBar({
  Tray, BrowserWindow, nativeImage, globalShortcut, screen, ipcMain, session, shell, app,
  iconPath, preloadPath, platform, settings, connection, openChat, openCalendar, log = () => {},
}) {
  let tray = null, panel = null, panelFor = null, height = 360, shortcut = false;

  const shown = () => tray !== null;

  function hide() {
    if (panel && !panel.isDestroyed() && panel.isVisible()) panel.hide();
  }

  function createPanel(target) {
    const url = panelUrl(target);
    if (!url) return null;
    const window = new BrowserWindow({
      width: PANEL_WIDTH, height, show: false, frame: false, resizable: false, movable: false, minimizable: false,
      maximizable: false, fullscreenable: false, skipTaskbar: true, alwaysOnTop: true, hasShadow: true,
      ...(platform === "darwin" ? { vibrancy: "popover", visualEffectState: "active", transparent: true } : {}),
      title: "Heinzelmännchen menu bar",
      webPreferences: {
        preload: preloadPath, session: session.fromPartition(`menubar-${Date.now()}-${Math.random().toString(36).slice(2)}`),
        contextIsolation: true, nodeIntegration: false, sandbox: true, webviewTag: false,
      },
    });
    window.on("blur", hide);
    window.on("closed", () => { if (panel === window) { panel = null; panelFor = null; } });
    // The panel shows only its own page; a link (Join a meeting) leaves for the default browser.
    window.webContents.on("will-navigate", (event, next) => {
      if (isPanelUrl(next, target)) return;
      event.preventDefault();
      if (/^https?:/.test(next)) void shell.openExternal(next);
    });
    window.webContents.setWindowOpenHandler(({ url: next }) => {
      if (/^https:/.test(next)) void shell.openExternal(next);
      return { action: "deny" };
    });
    void window.loadURL(url).catch(() => log("desktop.menubar.load_failed"));
    panel = window;
    panelFor = target;
    return window;
  }

  function toggle() {
    const target = connection();
    if (!target) return;
    if (panel && !panel.isDestroyed() && panelFor !== target) { panel.destroy(); panel = null; }
    const window = panel && !panel.isDestroyed() ? panel : createPanel(target);
    if (!window) return;
    if (window.isVisible()) { window.hide(); return; }
    place(window);
    window.show();
    window.focus();
  }

  function place(window) {
    if (!tray) return;
    const bounds = tray.getBounds();
    const area = screen.getDisplayMatching(bounds).workArea;
    window.setBounds(panelBounds(bounds, area, height));
  }

  ipcMain.on("hz:menubar", (event, message) => {
    if (!panel || panel.isDestroyed() || event.sender !== panel.webContents || event.senderFrame !== panel.webContents.mainFrame)
      return;
    if (!isPanelUrl(event.sender.getURL(), panelFor)) return;
    const request = panelRequest(message);
    if (!request) return;
    if (request.type === "height") {
      height = request.value;
      if (panel.isVisible()) place(panel);
    } else if (request.type === "close") hide();
    else if (request.type === "open-calendar") { hide(); openCalendar(); }
    else if (request.type === "open-chat") { hide(); openChat(request.session); }
  });

  function applyShortcut() {
    const wanted = shown() && settings().get("menuBarShortcut") === true;
    if (wanted === shortcut) return;
    if (wanted) {
      shortcut = globalShortcut.register(SHORTCUT, toggle);
      if (!shortcut) log("desktop.menubar.shortcut_unavailable");
    } else {
      globalShortcut.unregister(SHORTCUT);
      shortcut = false;
    }
  }

  /** Show or remove the item to match the setting. */
  function apply() {
    const wanted = settings().get("menuBarItem") === true;
    if (wanted && !tray) {
      const image = nativeImage.createFromPath(iconPath);
      if (platform === "darwin") image.setTemplateImage(true);
      tray = new Tray(image);
      tray.setToolTip("Heinzelmännchen");
      tray.on("click", toggle);
      tray.on("right-click", toggle);
    } else if (!wanted && tray) {
      hide();
      tray.destroy();
      tray = null;
      panel?.destroy();
      panel = null;
    }
    applyShortcut();
    app.emit("hz:menubar-changed");
  }

  return Object.freeze({ apply, toggle, shown, hide, destroy: () => {
    if (shortcut) globalShortcut.unregister(SHORTCUT);
    shortcut = false;
    panel?.destroy(); panel = null;
    tray?.destroy(); tray = null;
  } });
}
