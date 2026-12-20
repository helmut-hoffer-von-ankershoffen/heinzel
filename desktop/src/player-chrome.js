import { fileURLToPath } from "node:url";
import { siblingStack } from "./sibling-stack.js";
import { browserBounds, containsBounds, hasExactKeys } from "./mini-browser-policy.js";

/** @typedef {{action:'play'|'pause'|'redock'|'close'|'help'} | {action:'volume'|'resize', value:number} | {action:'move'|'place', x:number, y:number}} ChromeCommand */
/** Validate again in main: the preload is a capability, not an authorization boundary. */
export function chromeCommand(request) {
  const fields = { play: [], pause: [], redock: [], close: [], help: [], volume: ['value'], resize: ['value'], move: ['x', 'y'], place: ['x', 'y'] };
  if (!request || !Object.hasOwn(fields, request.action) || !hasExactKeys(request, ['action', ...fields[request.action]]))
    throw new Error('Invalid chrome command.');
  if (request.action === 'volume' && (!Number.isInteger(request.value) || request.value < 0 || request.value > 100)) throw new Error('Invalid volume.');
  if (request.action === 'resize' && (!Number.isInteger(request.value) || request.value < 202 || request.value > 1200)) throw new Error('Invalid width.');
  if (['move', 'place'].includes(request.action) && ![request.x, request.y].every((n) => Number.isInteger(n) && Math.abs(n) <= 10000)) throw new Error('Invalid movement.');
  return request;
}

/** Local controls only. Caller must supply the player/card dispatcher and modal visibility decision.
 * Floating coverage becomes active after the local control surface has loaded.
 */
export async function createPlayerChrome({ window, createView, session, dispatch, onUnavailable = () => {} }) {
  const url = new URL('./player-chrome.html', import.meta.url);
  const view = createView({ webPreferences: { ...(session ? { session } : { partition: "player-chrome" }), preload: fileURLToPath(new URL('./player-chrome-preload.cjs', import.meta.url)), sandbox: true, contextIsolation: true, nodeIntegration: false, webviewTag: false } });
  const contents = view.webContents;
  const owner = window.webContents;
  let shown = false;
  let closed = false;
  view.setVisible(false);
  contents.setWindowOpenHandler(() => ({ action: 'deny' }));
  contents.on('will-navigate', (event) => event.preventDefault());
  contents.on('will-redirect', (event) => event.preventDefault());
  contents.on('will-attach-webview', (event) => event.preventDefault());
  const stack = siblingStack(window);
  let floating = false;
  const hide = () => {
    shown = false;
    if (floating) stack.playerCover(view, null);
    floating = false;
    if (!window.isDestroyed()) view.setVisible(false);
  };
  const close = () => {
    if (closed) return;
    hide();
    closed = true;
    window.off('blur', hide);
    window.off('closed', close);
    owner.off('did-start-navigation', navigate);
    stack.release(view);
    if (!contents.isDestroyed()) contents.close({ waitForBeforeUnload: false });
  };
  const navigate = (event) => { if (event.isMainFrame && !event.isSameDocument) close(); };
  contents.once('render-process-gone', () => { close(); onUnavailable(); });
  window.on('blur', hide);
  window.on('closed', close);
  owner.on('did-start-navigation', navigate);
  try { await contents.loadURL(url.href); } catch (error) { close(); throw error; }
  if (closed) throw new Error('Player controls closed.');
  stack.attach(view, 'chrome');
  return {
    owns(event) { return event.sender === contents; },
    layout(bounds, { suppressed, playerReady, dispatcherReady }, card) {
      if (closed) return false;
      if (suppressed || !playerReady || !dispatcherReady || !window.isFocused()) { hide(); return false; }
      const controls = browserBounds(bounds, window.getContentSize());
      if (card && !containsBounds(card.bounds, controls)) { hide(); return false; }
      const scene = card?.bounds ?? controls;
      // The local view consumes input across the entire floating card. Only the provider's own native
      // rectangle is above it; the browser is below both. Workspace dialogs still hide all three.
      if (floating && !card) stack.playerCover(view, null);
      view.setBounds(scene);
      if (card || floating) contents.send("hz:player-chrome-layout", card ? {
        title: card.title, width: card.css.width, x: card.css.x, y: card.css.y,
        controlsTop: controls.y - scene.y, controlsHeight: controls.height,
      } : null);
      floating = Boolean(card);
      shown = true;
      view.setVisible(true);
      if (card) stack.playerCover(view, scene);
      return true;
    },
    handle(event, request) {
      if (closed || !shown || !window.isFocused() || event.sender !== contents || event.senderFrame !== contents.mainFrame || contents.getURL() !== url.href)
        throw new Error('Player controls unavailable.');
      return dispatch(chromeCommand(request));
    },
    hide, close,
  };
}
