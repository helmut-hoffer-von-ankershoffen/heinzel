import { type RefObject, useLayoutEffect, useState } from "react";
import { NATIVE_OVERLAYS, nativeCoverBounds, nativeIntersection, nativeSurfaceBounds } from "@/lib/nativeSurface";

type Request = (request: {
  action: "prepare" | "layout" | "close";
  bounds?: { x: number; y: number; width: number; height: number };
  takeFocus?: true;
}) => Promise<unknown>;
const api = () => (window as Window & { heinzelDesktop?: { albumSurface?: Request } }).heinzelDesktop?.albumSurface;

export const ALBUM_SURFACE_CHANGE = "hz-album-surface-change";

/** Position in the workspace, also while the card occupies its smaller presentation view. */
export function workspaceRect(element: HTMLElement | null) {
  if (!element) return;
  const box = element.getBoundingClientRect();
  const origin = element.closest("[data-album-surface-root]")?.getBoundingClientRect();
  return origin ? new DOMRect(box.x - origin.x, box.y - origin.y, box.width, box.height) : box;
}

export function workspacePoint(element: HTMLElement, x: number, y: number) {
  const origin = element.closest("[data-album-surface-root]")?.getBoundingClientRect();
  return { x: x - (origin?.x ?? 0), y: y - (origin?.y ?? 0) };
}

/** The shared React portal container moves with its event listeners and form values. The native clip uses the
 * card coordinates; the child document has the same viewport as the workspace, including at a window edge. */
export function useAlbumSurface(card: RefObject<HTMLElement | null>, enabled: boolean, active: boolean) {
  const request = enabled ? api() : undefined;
  const [container] = useState(() => document.createElement("div"));
  useLayoutEffect(() => {
    if (!request) return;
    document.body.append(container);
    if (!active) return () => container.remove();
    let popup: Window | null = null;
    let pointerCaptured = false;
    let pending = false,
      disposed = false,
      frame = 0,
      last = "",
      retryAt = 0;
    const footprint = document.createElement("div");
    footprint.className = "viewport-popover";
    footprint.dataset.nativeSurfaceContainer = "";
    footprint.dataset.dock = "floating";
    footprint.setAttribute("aria-hidden", "true");
    const marker = document.createElement("span");
    marker.dataset.nativePlayerControls = "";
    footprint.append(marker);
    const resize = new ResizeObserver(schedule);
    if (card.current) resize.observe(card.current);
    const mutations = new MutationObserver(schedule);
    const observe = (node: Node) =>
      mutations.observe(node, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["hidden", "inert", "open", "role", "class", "style", "data-dock", "data-fullscreen"],
      });
    observe(document.body);
    function schedule() {
      if (!disposed && !frame)
        frame = requestAnimationFrame(() => {
          frame = 0;
          void update();
        });
    }
    function relocate(destination: HTMLElement) {
      const source = container.ownerDocument;
      const focus = source.activeElement as HTMLElement | null;
      const focusedControl = source.hasFocus() && focus && container.contains(focus) ? focus : null;
      destination.append(container);
      focusedControl?.focus({ preventScroll: true });
      window.dispatchEvent(new Event(ALBUM_SURFACE_CHANGE));
      return focusedControl !== null;
    }
    function restore() {
      if (container.ownerDocument !== document) {
        pointerCaptured = false;
        relocate(document.body);
      }
      if (container.hasAttribute("data-album-surface-root")) {
        delete container.dataset.albumSurfaceRoot;
        container.removeAttribute("style");
      }
      footprint.remove();
      last = "";
      if (popup) {
        mutations.disconnect();
        if (!disposed) observe(document.body);
        popup = null;
        void request?.({ action: "close" }).catch(() => {});
      }
    }
    async function prepare() {
      if (pending || performance.now() < retryAt) return;
      pending = true;
      try {
        const name = await request?.({ action: "prepare" });
        if (typeof name !== "string" || disposed) return;
        const child = window.open("about:blank", name);
        if (!child) throw new Error("Album view unavailable.");
        popup = child;
        child.name = "";
        child.opener = null;
        const base = child.document.createElement("base");
        base.href = new URL(".", document.baseURI).href;
        child.document.head.append(base);
        const styles: Promise<unknown>[] = [];
        for (const style of document.head.querySelectorAll<HTMLStyleElement | HTMLLinkElement>(
          'style, link[rel="stylesheet"]',
        )) {
          const clone = style.cloneNode(true) as HTMLStyleElement | HTMLLinkElement;
          if (style instanceof HTMLLinkElement) {
            if (new URL(style.href).origin !== window.location.origin) continue;
            (clone as HTMLLinkElement).href = style.href;
            styles.push(
              new Promise((resolve, reject) => {
                clone.addEventListener("load", resolve, { once: true });
                clone.addEventListener("error", reject, { once: true });
              }),
            );
          }
          child.document.head.append(clone);
        }
        let timeout: ReturnType<typeof setTimeout> | undefined;
        try {
          await Promise.race([
            Promise.all(styles),
            new Promise((_, reject) => {
              timeout = setTimeout(() => reject(new Error("Album stylesheet unavailable.")), 3000);
            }),
          ]);
        } finally {
          clearTimeout(timeout);
        }
        if (disposed || popup !== child) return;
        child.addEventListener(
          "pagehide",
          () => {
            if (popup === child) restore();
          },
          { once: true },
        );
        child.document.addEventListener("fullscreenchange", schedule);
        observe(child.document.body);
      } catch {
        if (disposed) return;
        restore();
        retryAt = performance.now() + 2000;
      } finally {
        pending = false;
        schedule();
      }
    }
    async function update() {
      const current = card.current;
      const browser = document.querySelector("[data-native-browser-surface]");
      const area = browser?.getBoundingClientRect();
      const blocked =
        document.hidden ||
        !current ||
        current.hidden ||
        current.dataset.dock !== "floating" ||
        !area?.width ||
        !area.height ||
        Array.from(document.querySelectorAll(NATIVE_OVERLAYS)).some(
          (node) =>
            node !== footprint &&
            node !== current &&
            !current.contains(node) &&
            !node.closest("[hidden],[inert]") &&
            node.getClientRects().length,
        );
      if (blocked || !current) {
        restore();
        return;
      }
      const full = current.querySelector<HTMLElement>('[data-fullscreen="true"]');
      const box = full ? new DOMRect(0, 0, window.innerWidth, window.innerHeight) : workspaceRect(current);
      if (!box || box.width < 1 || box.height < 1) {
        restore();
        return;
      }
      const bounds = nativeIntersection(
        { x: 0, y: 0, width: window.innerWidth, height: window.innerHeight },
        nativeCoverBounds(box),
      );
      if (!bounds) {
        restore();
        return;
      }
      const overlaps = area && nativeIntersection(nativeSurfaceBounds(area), bounds);
      // Reparenting during a drag or resize would discard the control's pointer capture.
      if (pointerCaptured && container.ownerDocument === document) return;
      if (!overlaps && !pointerCaptured) {
        restore();
        return;
      }
      if (!popup || popup.closed) {
        restore();
        void prepare();
        return;
      }
      if (pending) return;
      const root = popup.document.documentElement;
      if (root.className !== document.documentElement.className) root.className = document.documentElement.className;
      if (root.style.cssText !== document.documentElement.style.cssText)
        root.style.cssText = document.documentElement.style.cssText;
      const { x, y, width, height } = bounds;
      const key = [x, y, width, height, window.innerWidth, window.innerHeight, window.devicePixelRatio].join(",");
      if (key === last) return;
      last = key;
      footprint.style.cssText = `position:fixed;pointer-events:none;left:${x}px;top:${y}px;width:${width}px;height:${height}px`;
      if (!footprint.isConnected) document.body.append(footprint);
      container.dataset.albumSurfaceRoot = "";
      container.style.cssText = `position:absolute;left:0;top:0;width:${window.innerWidth}px;height:${window.innerHeight}px;transform:translate(${-x}px,${-y}px)`;
      const takeFocus = container.ownerDocument !== popup.document && relocate(popup.document.body);
      try {
        await request?.({ action: "layout", bounds, ...(takeFocus ? { takeFocus: true } : {}) });
      } catch {
        if (!disposed && key === last) {
          restore();
          retryAt = performance.now() + 2000;
        }
      }
    }
    const focus = () => {
      last = "";
      schedule();
    };
    const capture = () => {
      pointerCaptured = true;
    };
    const release = () => {
      pointerCaptured = false;
      schedule();
    };
    container.addEventListener("gotpointercapture", capture);
    container.addEventListener("lostpointercapture", release);
    window.addEventListener("resize", focus);
    window.addEventListener("focus", focus);
    document.addEventListener("visibilitychange", schedule);
    const timer = window.setInterval(schedule, 500);
    schedule();
    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      clearInterval(timer);
      resize.disconnect();
      mutations.disconnect();
      container.removeEventListener("gotpointercapture", capture);
      container.removeEventListener("lostpointercapture", release);
      window.removeEventListener("resize", focus);
      window.removeEventListener("focus", focus);
      document.removeEventListener("visibilitychange", schedule);
      restore();
      container.remove();
    };
  }, [container, card, request, active]);
  return request ? container : document.body;
}
