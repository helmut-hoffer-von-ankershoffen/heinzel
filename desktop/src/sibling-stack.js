// Layers are main-process policy, never supplied by a guest or renderer.
import { containsBounds } from "./mini-browser-policy.js";
const LAYERS = ["browser", "floatingChrome", "media", "chrome"];
const stacks = new WeakMap();

/** Own attachment order only. Callers retain visibility, bounds and WebContents lifetime.
 * Chrome must be a separate trusted sibling, not BrowserWindow's underlying renderer.
 * Only a visible local control view can cover a floating card above a browser.
 */
export function siblingStack(window) {
  if (stacks.has(window)) return stacks.get(window);
  const entries = new Map();
  const observers = new Set();
  let cover = null, coveringView;
  const reorder = (view, layer) => {
    window.contentView.addChildView(view);
    for (const higher of LAYERS.slice(LAYERS.indexOf(layer) + 1)) {
      for (const [sibling, role] of entries) if (role === higher) window.contentView.addChildView(sibling);
    }
  };
  const stack = {
    attach(view, layer) {
      if (!LAYERS.includes(layer)) throw new Error("Unknown sibling layer.");
      if (window.isDestroyed()) throw new Error("Surface window is closed.");
      if (entries.has(view)) {
        if (entries.get(view) !== layer) throw new Error("Sibling layer cannot change.");
        return;
      }
      entries.set(view, layer);
      reorder(view, layer);
    },
    playerCover(view, bounds) {
      const current = entries.get(view);
      if (current !== "chrome" && current !== "floatingChrome") return;
      const layer = bounds ? "floatingChrome" : "chrome";
      if (current !== layer && !window.isDestroyed()) {
        entries.set(view, layer);
        reorder(view, layer);
      }
      if (!bounds && coveringView !== view) return;
      coveringView = bounds ? view : undefined;
      if ((!bounds && !cover) || (containsBounds(cover, bounds) && containsBounds(bounds, cover))) return;
      cover = bounds;
      for (const notify of observers) notify();
    },
    covers(rect) { return Boolean(containsBounds(cover, rect)); },
    observeCover(notify) { observers.add(notify); return () => observers.delete(notify); },
    release(view) {
      if (!entries.has(view)) return;
      if (coveringView === view) stack.playerCover(view, null);
      if (!window.isDestroyed()) window.contentView.removeChildView(view);
      entries.delete(view);
    },
  };
  // Guest owners release on navigation, close and quit; the weak key needs no window listener.
  stacks.set(window, stack);
  return stack;
}
