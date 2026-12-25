// The left column: whether it is open or folded to its icons, and how wide. The person's own choice is remembered. A
// window that gets narrow folds the column too, but that is the window's doing: it is never stored as a choice, and a
// window that is wide again brings the column back as the person had it.
import { useCallback, useEffect, useRef, useState } from "react";
import { navigationWidth, readNavigationWidth, writeNavigationWidth } from "@/lib/navigationWidth";

/** From here on the window has room for the open column. */
const ROOMY = 1024;
/** What the person chose; without it the column is open where there is room. */
const CHOICE = "hz.nav.open";
/**
 * The person's own fold. Not "false": earlier versions stored that for a window that got narrow as well, so it says
 * nothing about the person. They read any other word as folded, so this one holds for them too.
 */
const FOLDED = "folded";
/** Opened by the person in a narrow window: it stays open there after a reload. Any fold ends it. */
const OPEN_IN_NARROW = "hz.nav.open.narrow";

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string | null): void {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    // Not remembered.
  }
}

/** `held`: the window's width never folds it (the phone app, which has a drawer). */
export function useNavigationOpen(held: boolean): [boolean, (change: (open: boolean) => boolean) => void] {
  const [column, setColumn] = useState(() => ({
    chosen: read(CHOICE) !== FOLDED,
    folded: window.innerWidth < ROOMY && read(OPEN_IN_NARROW) !== "true",
  }));
  const open = column.chosen && !column.folded;
  const now = useRef(open);
  now.current = open;
  useEffect(() => {
    let width = window.innerWidth;
    const fit = () => {
      const before = width;
      width = window.innerWidth;
      // A phone also fires resize for the browser's toolbars and keyboard, at the same width.
      if (width === before) return;
      const roomy = width >= ROOMY;
      if (!roomy && (width > before || held)) return;
      write(OPEN_IN_NARROW, null);
      setColumn((current) => (current.folded === !roomy ? current : { ...current, folded: !roomy }));
    };
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [held]);
  const choose = useCallback((change: (open: boolean) => boolean) => {
    const next = change(now.current);
    now.current = next;
    write(CHOICE, next ? "true" : FOLDED);
    write(OPEN_IN_NARROW, next && window.innerWidth < ROOMY ? "true" : null);
    setColumn({ chosen: next, folded: false });
  }, []);
  return [open, choose];
}

/** Its width and what its edge needs to be pulled, for `SidebarResizer`. */
export function useNavigationWidth(room: Parameters<typeof navigationWidth>[1]) {
  const [wanted, setWanted] = useState(readNavigationWidth);
  const shown = navigationWidth(wanted, room);
  return {
    ...shown,
    onChange: (width: number, final: boolean) => {
      const next = navigationWidth(width, room).width;
      setWanted(next);
      if (final) writeNavigationWidth(next);
    },
  };
}
