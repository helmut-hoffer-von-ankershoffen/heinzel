const { contextBridge, ipcRenderer } = require("electron");

// macOS draws the traffic lights inside the web's 44 px title bar row (window-options.js); elsewhere the native frame stays.
const mac = /^Mac/.test(globalThis.navigator?.platform ?? "");
const titlebar = mac ? Object.freeze({ height: 44, left: 80, right: 0 }) : null;

// The bridge exposes fixed product operations, a capability label, the title bar insets and a full-screen listener;
// no raw IPC or credential material reaches the page.
if (globalThis.location?.href !== "about:blank") contextBridge.exposeInMainWorld("heinzelDesktop", Object.freeze({
  workspaces: Object.freeze({
    currentName: () => ipcRenderer.invoke("hz:workspace-menu", "name"),
    open: () => ipcRenderer.invoke("hz:workspace-menu", "open"),
  }),
  album: (action, options = {}) => ipcRenderer.invoke("hz:album", action, options),
  // The albums this app can play; without it the page offers only the first one.
  albums: Object.freeze(["stay-close-until-we-see-the-light", "dreaming-of-electric-snow"]),
  clientFlavor: "electron",
  workspaceAudio: true,
  browserPlayerChrome: true,
  albumSurface: (request) => ipcRenderer.invoke("hz:album-surface", request),
  titlebar,
  browser: (request) => ipcRenderer.invoke("hz:browser", request),
  onPlayerIntent: (callback) => {
    const listener = (_event, intent) => callback(intent);
    ipcRenderer.on("hz:player-intent", listener);
    return () => ipcRenderer.removeListener("hz:player-intent", listener);
  },
  player: (request) => ipcRenderer.invoke("hz:player", request),
  // Settings: whether links open in the built-in browser (true) or the system's default browser (false). Stored by
  // the desktop app itself; called with no argument it only reads the choice.
  linkMode: (inBrowser) => ipcRenderer.invoke("hz:link-mode", typeof inBrowser === "boolean" ? inBrowser : null),
  lifecycle: () => ipcRenderer.invoke("hz:lifecycle"),
  about: () => ipcRenderer.invoke("hz:about"),
  // System loopback is offered only where Electron main reports it; a choice arms exactly one capture.
  systemAudio: () => ipcRenderer.invoke("hz:system-audio"),
  audioSource: (source) => ipcRenderer.invoke("hz:audio-source", source === "system" ? "system" : "workspace"),
  onFullscreen: (callback) => {
    const listener = (_event, full) => callback(full === true);
    ipcRenderer.on("hz:fullscreen", listener);
    return () => ipcRenderer.removeListener("hz:fullscreen", listener);
  },
}));

// Only trusted native input in this main frame lets the next external link open in the default browser.
const activate = (event) => { if (event.isTrusted) void ipcRenderer.invoke("hz:user-activation").catch(() => {}); };
// A key activates a link or button only as Enter or Space, and never while the person types into a field.
const editable = (target) => typeof Element === "function" && target instanceof Element
  && (target.isContentEditable === true || target.closest?.("input, textarea, select, [contenteditable]") != null);
const activateKey = (event) => { if ((event.key === "Enter" || event.key === " ") && !editable(event.target)) activate(event); };
for (const name of ["pointerdown", "keydown", "click"]) document.addEventListener(name, name === "keydown" ? activateKey : activate, true);
document.addEventListener("pointerup", event => {
  if (event.target instanceof HTMLInputElement && event.target.hasAttribute("data-album-seek")) activate(event);
}, true);
// A track chosen from the album's native select menu reaches the page only as a trusted change event.
document.addEventListener("change", event => {
  if (typeof HTMLSelectElement === "function" && event.target instanceof HTMLSelectElement
    && event.target.hasAttribute("data-album-track")) activate(event);
}, true);

// A trusted native click is required; renderer scripts receive no callable external-opening bridge.
document.addEventListener("click", (event) => {
  if (!event.isTrusted || event.button !== 0 || !navigator.userActivation.isActive || !(event.target instanceof Element)) return;
  const about = event.target.closest("[data-hz-about-dialog] a[href]");
  if (about instanceof HTMLAnchorElement && !event.defaultPrevented) {
    const repository = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel";
    const release = `${repository}/releases/tag/v`;
    const action = about.href === repository ? "repository" : about.href.startsWith(release) ? "release" : null;
    if (action) {
      event.preventDefault();
      void ipcRenderer.invoke("hz:about-link", action, action === "release" ? about.href.slice(release.length) : null).catch(() => {});
      return;
    }
  }
  const anchor = event.target.closest("a[data-hz-public-media]");
  if (!(anchor instanceof HTMLAnchorElement)) return;
  event.preventDefault();
  const failed = () => anchor.dispatchEvent(new CustomEvent("hz-public-media-result", { detail: false }));
  void ipcRenderer.invoke("hz:public-media", anchor.href).then((opened) => { if (opened !== true) failed(); }, failed);
}, true);

ipcRenderer.on("hz:album-change", (_event, snapshot) => {
  window.dispatchEvent(new CustomEvent("heinzel-album-change", { detail: snapshot }));
});
