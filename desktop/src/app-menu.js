/** The web app event the menu items raise; the page decides what each one opens. */
export const MENU_EVENT = "hz:menu";

const SITE = "https://heinzel.team";
const REPOSITORY = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel";
/** Pages the Help menu opens: the project site (mkdocs `site_url`) and the repository. Nothing else may open. */
export const HELP_URLS = Object.freeze({
  help: `${SITE}/`,
  tour: `${SITE}/guides/tour/`,
  catalog: `${SITE}/CATALOG/`,
  repository: REPOSITORY,
  start: `${SITE}/guides/install/`,
  support: `${REPOSITORY}/issues`,
  feedback: `${REPOSITORY}/issues/new`,
  privacy: `${SITE}/privacy/`,
  imprint: `${SITE}/imprint/`,
});

/** About has two destinations. Release versions cannot add a path, query or fragment. */
export function aboutLinkUrl(action, version) {
  if (action === "repository") return REPOSITORY;
  if (action !== "release" || typeof version !== "string" || version.length > 80 ||
      !/^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$/.test(version)) return null;
  return `${REPOSITORY}/releases/tag/v${version}`;
}

/** Whether a link may leave the app: https on the project site or under the project's GitHub account. */
export function isAllowedHelpUrl(target) {
  try {
    const url = new URL(target);
    if (url.protocol !== "https:" || url.username || url.password) return false;
    return url.hostname === "heinzel.team" ||
      (url.hostname === "github.com" && url.pathname.startsWith("/helmut-hoffer-von-ankershoffen/"));
  } catch {
    return false;
  }
}

/**
 * The macOS application menu, as data: About and Settings and Check for Updates open the web app's own screens
 * through `send(action)`; the rest are the standard roles. Pure, so a unit test can read it without Electron.
 */
export function appMenuTemplate({ name, send, open, devTools = false, menuBar = null }) {
  return [
    {
      label: name,
      submenu: [
        { label: `About ${name}`, click: () => send("about") },
        { type: "separator" },
        { label: "Settings\u2026", accelerator: "Command+,", click: () => send("settings") },
        { label: "Check for Updates\u2026", click: () => send("updates") },
        { label: "Workspaces\u2026", accelerator: "CommandOrControl+Shift+,", click: () => send("connection") },
        ...(menuBar ? [
          { type: "separator" },
          { label: "Show in Menu Bar", type: "checkbox", checked: menuBar.item, click: () => menuBar.toggle("menuBarItem") },
          // The global shortcut opens the menu bar panel; ⌥Space, on by default as in the Mac app.
          { label: "Menu Bar Shortcut \u2325Space", type: "checkbox", checked: menuBar.shortcut, enabled: menuBar.item,
            click: () => menuBar.toggle("menuBarShortcut") },
        ] : []),
        { type: "separator" },
        { role: "services" },
        { type: "separator" },
        { role: "hide", label: `Hide ${name}` },
        { role: "hideOthers" },
        { role: "unhide" },
        { type: "separator" },
        { role: "quit", label: `Quit ${name}` },
      ],
    },
    {
      label: "File",
      submenu: [
        { label: "New Chat", accelerator: "CommandOrControl+N", click: () => send("new-chat") },
        { type: "separator" },
        // The page may take Cmd+W for the browser's selected tab; the window closes when it does not.
        { label: "New Tab", accelerator: "CommandOrControl+T", click: () => send("new-tab") },
        { label: "Close Tab", accelerator: "CommandOrControl+W", click: () => send("close-tab") },
        { role: "close", label: "Close Window", accelerator: "CommandOrControl+Shift+W" },
      ],
    },
    { role: "editMenu" },
    {
      label: "View",
      submenu: [
        { label: "Search\u2026", accelerator: "CommandOrControl+K", click: () => send("search") },
        { label: "Toggle Sidebar", accelerator: "CommandOrControl+B", click: () => send("sidebar") },
        { type: "separator" },
        { label: "Toggle Terminal", accelerator: "CommandOrControl+J", click: () => send("terminal") },
        { label: "Toggle Browser", accelerator: "CommandOrControl+Shift+B", click: () => send("browser") },
        { label: "Toggle Side Chat", accelerator: "CommandOrControl+;", click: () => send("chat") },
        { label: "Show Notifications", accelerator: "CommandOrControl+Shift+N", click: () => send("notifications") },
        { type: "separator" },
        { role: "resetZoom" },
        { role: "zoomIn" },
        { role: "zoomOut" },
        { type: "separator" },
        { role: "reload" },
        ...(devTools ? [{ role: "toggleDevTools" }] : []),
        { type: "separator" },
        { role: "togglefullscreen" },
      ],
    },
    {
      label: "Go",
      submenu: [
        { label: "Today", accelerator: "CommandOrControl+1", click: () => send("go:today") },
        { label: `${name}`, accelerator: "CommandOrControl+2", click: () => send("go:heinzel") },
        { label: "Team", accelerator: "CommandOrControl+3", click: () => send("go:team") },
        { label: "Plugins", accelerator: "CommandOrControl+4", click: () => send("go:plugins") },
      ],
    },
    { role: "windowMenu" },
    {
      role: "help",
      submenu: [
        { label: `${name} Help`, click: () => open(HELP_URLS.help) },
        { label: "Getting Started", click: () => open(HELP_URLS.start) },
        { label: "Product Tour", click: () => open(HELP_URLS.tour) },
        { label: "In-App Help", click: () => send("help") },
        { label: "Plugin Catalog", click: () => open(HELP_URLS.catalog) },
        { label: "View Release Notes", click: () => send("changelog") },
        {
          label: "Troubleshooting",
          submenu: [
            { label: "Run Doctor", click: () => send("doctor") },
            { label: "Copy Diagnostics", click: () => send("copy") },
            { label: "Restart Background Service\u2026", click: () => send("daemon") },
          ],
        },
        { type: "separator" },
        { label: "Get Support", click: () => open(HELP_URLS.support) },
        { label: "Report an Issue\u2026", click: () => open(HELP_URLS.feedback) },
        { label: `${name} on GitHub`, click: () => open(HELP_URLS.repository) },
        { type: "separator" },
        { label: "Privacy Policy", click: () => open(HELP_URLS.privacy) },
        { label: "Imprint", click: () => open(HELP_URLS.imprint) },
      ],
    },
  ];
}

/** Actions the app itself asks of the page, with no menu item: a link opened a browser tab, so show the panel. */
export const APP_ACTIONS = ["browser-show", "calendar"];

/** Runs in the web document. Older workspace servers expose Settings and Profile but no workspace switcher. */
export function installLegacyWorkspaceMenu(origin) {
  const bridge = window.heinzelDesktop?.workspaces;
  if (location.origin !== origin || !bridge) return;
  const menuSelector = '[role="menu"]';
  function update(menu) {
    const settings = menu.querySelector('a[role="menuitem"][href*="?settings="]');
    if (!settings || !menu.querySelector('a[role="menuitem"][href="/profile"]')) return;
    const fallback = menu.querySelector("[data-hz-legacy-workspaces]");
    const modern = Array.from(menu.querySelectorAll('[role="menuitem"][aria-haspopup="dialog"]:not([data-hz-legacy-workspaces])'))
      .find(action => /^Workspaces…(?:\s|$)/.test((action.getAttribute("aria-label") ?? action.textContent).trim()));
    if (modern) {
      if (fallback && document.activeElement === fallback) modern.focus({ preventScroll: true });
      fallback?.remove();
      return;
    }
    if (fallback) return;
    const item = document.createElement("button");
    item.type = "button";
    item.dataset.hzLegacyWorkspaces = "";
    item.className = settings.className;
    item.setAttribute("role", "menuitem");
    item.setAttribute("aria-haspopup", "dialog");
    item.setAttribute("aria-label", "Workspaces…");
    const icon = document.createElement("span");
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = "↔";
    const name = document.createElement("span");
    name.className = "ml-auto min-w-0 truncate text-right text-ui-sm text-muted-foreground";
    item.append(icon, document.createTextNode("Workspaces…"), name);
    settings.after(item);
    void bridge.currentName().then(value => {
      if (item.isConnected && typeof value === "string" && value.trim()) {
        name.textContent = value.trim();
        item.setAttribute("aria-label", "Workspaces… " + name.textContent);
      }
    }).catch(() => {});
    item.onclick = async () => {
      if (item.disabled) return;
      item.disabled = true;
      try {
        if (await bridge.open() && item.isConnected) window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
      } catch { /* Leave the profile open for another attempt. */ }
      finally { item.disabled = false; }
    };
  }
  document.querySelectorAll(menuSelector).forEach(update);
  new MutationObserver(records => {
    for (const record of records) {
      for (const node of record.addedNodes) {
        if (!(node instanceof Element)) continue;
        const menu = node.closest(menuSelector);
        if (menu) update(menu);
        else node.querySelectorAll(menuSelector).forEach(update);
      }
    }
  }).observe(document.body, { childList: true, subtree: true });
}
export const ACTIONS = [
  "about", "settings", "updates", "changelog", "doctor", "copy", "daemon",
  "search", "sidebar", "terminal", "browser", "chat", "new-chat", "new-tab", "close-tab", "notifications", "help",
  "go:today", "go:heinzel", "go:team", "go:plugins",
  "connection",
];

/**
 * The script that tells the page which menu item was chosen; the action is one of a fixed few. It evaluates to true
 * when the page took the action and called preventDefault on the (cancelable) event.
 */
export function menuScript(action) {
  if (!ACTIONS.includes(action) && !APP_ACTIONS.includes(action)) throw new Error("Unknown menu action.");
  return `!window.dispatchEvent(new CustomEvent(${JSON.stringify(MENU_EVENT)}, { detail: ${JSON.stringify(action)}, cancelable: true }))`;
}

/** One structured log line per menu action: stable event name, fields, no data from the page. */
export function menuLogLine(action, outcome) {
  return JSON.stringify({ event: "desktop.menu.action", action, outcome });
}

/** The structured line for a Help link: the host only, never the whole URL. */
export function helpLogLine(url, allowed) {
  let host = "invalid";
  try {
    host = new URL(url).hostname;
  } catch {
    // an unparsable link is logged as blocked with an invalid host
  }
  return JSON.stringify({ event: "desktop.help.open", target_host: host, outcome: allowed ? "opened" : "blocked" });
}
