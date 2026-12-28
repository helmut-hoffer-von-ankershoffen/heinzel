// Where a notice floats that comes by itself, such as an update that is about to begin: over the page, at its foot, and
// never over the chat, the field one writes in or "Inside NAME". With the chat alone on the screen it stands below its
// head. The shell says which of the two is there; without a shell a notice stands where its own classes put it.
import { type CSSProperties, useLayoutEffect, useState, useSyncExternalStore } from "react";

type Over = { box: HTMLElement; at: "page" | "chat" } | null;

/** How far it keeps from the edges, and how wide it gets. */
const GAP = 16;
const WIDEST = 384;

let over: Over = null;
const listeners = new Set<() => void>();

export function placeNotices(next: Over): void {
  if (over?.box === next?.box && over?.at === next?.at) return;
  over = next;
  for (const tell of listeners) tell();
}

const subscribe = (tell: () => void) => {
  listeners.add(tell);
  return () => void listeners.delete(tell);
};

function measure({ box, at }: NonNullable<Over>): CSSProperties | undefined {
  // The answers of the chat are as wide as its foot: what stands beside them is not covered either.
  const wide = (at === "chat" && box.querySelector("[data-chat-foot]")) || box;
  const { left, right, bottom, width } = wide.getBoundingClientRect();
  if (width === 0) return undefined;
  const place = {
    left: "auto",
    right: Math.round(window.innerWidth - right + GAP),
    width: Math.round(Math.min(WIDEST, right - left - 2 * GAP)),
  };
  if (at === "page")
    return {
      ...place,
      top: "auto",
      bottom: Math.round(window.innerHeight - Math.min(bottom, window.innerHeight) + GAP),
    };
  const head = box.querySelector(".chat-panel-header")?.getBoundingClientRect().bottom ?? 0;
  return { ...place, bottom: "auto", top: Math.round(head + GAP / 2) };
}

/** The place for a `fixed` notice; `shown` is whether there is one now, for without one nothing is measured. */
export function useNoticePlace(shown: boolean): CSSProperties | undefined {
  const now = useSyncExternalStore(subscribe, () => over);
  const [style, setStyle] = useState<CSSProperties>();
  useLayoutEffect(() => {
    if (!shown || !now) return setStyle(undefined);
    const read = () => setStyle(measure(now));
    read();
    const sizes = new ResizeObserver(read);
    sizes.observe(now.box);
    const foot = now.box.querySelector("[data-chat-foot]");
    if (foot) sizes.observe(foot);
    window.addEventListener("resize", read);
    return () => {
      sizes.disconnect();
      window.removeEventListener("resize", read);
    };
  }, [shown, now]);
  return style;
}
