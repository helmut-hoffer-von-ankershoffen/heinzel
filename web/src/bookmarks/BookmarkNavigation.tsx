// The navigation's bookmarks: the whole tree. Folders open and close (remembered), every bookmark has its favicon.
import { ChevronRight, Folder, GripVertical } from "lucide-react";
import { type KeyboardEvent, type PointerEvent, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import type { SchemaBookmark, SchemaBookmarkList } from "@/api/client";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { NAV_LIST, RAIL_LIST } from "@/layout/navRows";
import { cn } from "@/lib/utils";
import { Favicon } from "./Favicon";
import { openBookmark } from "./open";
import { useBookmarks, useFetchMissingFavicons, useOptimisticMove } from "./queries";
import {
  entries,
  movedList,
  type Place,
  reorderPlace,
  shownEntries,
  siblings,
  stepPlace,
  type TreeKey,
  topLevel,
  treeStep,
} from "./tree";

type Props = Readonly<{
  compact?: boolean;
  /** The navigation's own link styles, so a bookmark looks like its neighbours. */
  linkClass: string;
}>;

const OPEN = "hz.bookmarks.open";
const HINT = "hz-bookmarks-reorder-hint";
/** Within this many pixels of the tree's top or bottom edge a drag scrolls it. */
const EDGE = 28;
const KEYS: readonly string[] = ["ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight", "Home", "End"];

/** The folders open in the navigation, remembered in this browser; storage may be unavailable, which is fine. */
function useOpenFolders(): [Set<string>, (id: string, open: boolean) => void] {
  const [open, setOpen] = useState<Set<string>>(() => {
    try {
      const stored: unknown = JSON.parse(localStorage.getItem(OPEN) ?? "[]");
      return new Set(Array.isArray(stored) ? stored.filter((id): id is string => typeof id === "string") : []);
    } catch {
      return new Set();
    }
  });
  const set = (id: string, value: boolean) =>
    setOpen((current) => {
      const next = new Set(current);
      if (value) next.add(id);
      else next.delete(id);
      try {
        localStorage.setItem(OPEN, JSON.stringify([...next]));
      } catch {
        // Not remembered then.
      }
      return next;
    });
  return [open, set];
}

export function BookmarkNavigation({ compact = false, linkClass }: Props) {
  const bookmarks = useBookmarks();
  const [open, setFolder] = useOpenFolders();
  const [focused, setFocused] = useState<string | null>(null);
  const tree = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const mover = useOptimisticMove();
  // What a screen reader hears of a move: the new place, or that the earlier order is back.
  const [said, setSaid] = useState("");
  // The entry dragged by its grip and the place it would land, as the pointer moves.
  const [drag, setDrag] = useState<{ id: string; place: Place | null } | null>(null);
  const dragged = useRef<{ id: string; place: Place | null } | null>(null);
  useFetchMissingFavicons(bookmarks.data);
  const all = entries(bookmarks.data);
  const dragId = drag?.id;
  const stopDrag = (message?: string) => {
    dragged.current = null;
    setDrag(null);
    if (message) setSaid(message);
  };
  useEffect(() => {
    if (!dragId) return;
    const cancel = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape") return;
      dragged.current = null;
      setDrag(null);
      setSaid(t("bookmarks.dragCancel", { title: all.find((entry) => entry.id === dragId)?.title ?? "" }));
    };
    window.addEventListener("keydown", cancel);
    return () => window.removeEventListener("keydown", cancel);
  }, [dragId, all]);
  // Move one entry now; hz's answer replaces the shown order, a refusal puts the earlier order back.
  const move = (entry: SchemaBookmark, place: Place) => {
    const list = bookmarks.data;
    if (!list) return;
    const row = siblings(movedList(list, entry.id, place), entry.parent ?? null);
    const position = String(row.findIndex((item) => item.id === entry.id) + 1);
    mover.mutate(
      { entry: entry.id, ...place },
      {
        onSuccess: () => setSaid(t("bookmarks.moved", { title: entry.title, position, count: String(row.length) })),
        onError: () => setSaid(t("bookmarks.moveFailed", { title: entry.title })),
      },
    );
  };
  if (!all.length) return null;
  const icon = (entry: SchemaBookmark) => (
    <Favicon image={entry.origin ? bookmarks.data?.favicons?.[entry.origin] : null} className="size-(--icon)" />
  );
  // The collapsed rail has no room for a tree: it keeps the top-level bookmarks as icons.
  if (compact) {
    const top = topLevel(bookmarks.data);
    if (!top.length) return null;
    return (
      <ul aria-label={t("bookmarks.title")} className={cn(RAIL_LIST, "mt-2")}>
        {top.map((entry) => (
          <li key={entry.id}>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className={linkClass}
              title={entry.title}
              aria-label={entry.title}
              onClick={() => openBookmark(entry.url)}
            >
              {icon(entry)}
            </Button>
          </li>
        ))}
      </ul>
    );
  }
  const shown = shownEntries(bookmarks.data, open);
  // One item of the tree is in the tab order: the one last focused, else the first.
  const tabStop = shown.some((entry) => entry.id === focused) ? focused : shown[0]?.id;
  // A step either moves or folds, never both: the item to focus is drawn already.
  const focus = (id: string) => {
    setFocused(id);
    tree.current?.querySelector<HTMLElement>(`[data-bookmark="${id}"]`)?.focus();
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const current = (event.target as HTMLElement).dataset?.bookmark;
    // Alt with Up or Down moves the entry among its neighbours in the same folder, and says where it went.
    if (current && event.altKey && !event.ctrlKey && !event.metaKey && /^Arrow(Up|Down)$/.test(event.key)) {
      event.preventDefault();
      const entry = all.find((item) => item.id === current);
      if (!entry || !bookmarks.data) return;
      const place = stepPlace(bookmarks.data, entry, event.key === "ArrowUp" ? -1 : 1);
      if (place) move(entry, place);
      else setSaid(t(event.key === "ArrowUp" ? "bookmarks.atFirst" : "bookmarks.atLast", { title: entry.title }));
      return;
    }
    if (!current || !KEYS.includes(event.key) || event.altKey || event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    const step = treeStep(shown, open, current, event.key as TreeKey);
    if (step.open) setFolder(step.open, true);
    if (step.close) setFolder(step.close, false);
    if (step.focus) focus(step.focus);
  };
  // The grip: press, drag along the tree and release; the entry lands before the neighbour the pointer is above.
  const track = (event: PointerEvent<HTMLElement>, entry: SchemaBookmark) => {
    const list = bookmarks.data;
    const box = tree.current?.getBoundingClientRect();
    if (!list || !box) return null;
    if (tree.current && event.clientY < box.top + EDGE) tree.current.scrollTop -= 10;
    else if (tree.current && event.clientY > box.bottom - EDGE) tree.current.scrollTop += 10;
    const rows = siblings(list, entry.parent ?? null).flatMap((item) => {
      const rect = tree.current?.querySelector(`[data-bookmark="${item.id}"]`)?.getBoundingClientRect();
      return rect ? [{ id: item.id, top: rect.top, bottom: rect.bottom }] : [];
    });
    return reorderPlace(list, entry, rows, event.clientY);
  };
  const grip = (entry: SchemaBookmark) => ({
    onPointerDown: (event: PointerEvent<HTMLElement>) => {
      if (event.button !== 0) return;
      event.preventDefault();
      try {
        event.currentTarget.setPointerCapture(event.pointerId);
      } catch {
        // A pointer that is gone already; the drag then follows the events it still gets.
      }
      dragged.current = { id: entry.id, place: null };
      setDrag(dragged.current);
      setSaid(t("bookmarks.dragStart", { title: entry.title }));
    },
    onPointerMove: (event: PointerEvent<HTMLElement>) => {
      if (dragged.current?.id !== entry.id) return;
      const place = track(event, entry);
      if (place?.before !== dragged.current.place?.before || Boolean(place) !== Boolean(dragged.current.place)) {
        dragged.current = { id: entry.id, place };
        setDrag(dragged.current);
      }
    },
    onPointerUp: (event: PointerEvent<HTMLElement>) => {
      if (dragged.current?.id !== entry.id) return;
      const place = track(event, entry);
      stopDrag();
      if (place) move(entry, place);
    },
    onPointerCancel: () => {
      if (dragged.current?.id === entry.id) stopDrag(t("bookmarks.dragCancel", { title: entry.title }));
    },
  });
  // Where the drop line is drawn: above the entry it lands before, else under the last row of the folder.
  const indicator = (() => {
    if (!drag?.place) return {};
    const { before, parent } = drag.place;
    if (before) return { before };
    const last = siblings(bookmarks.data as SchemaBookmarkList, parent).at(-1);
    const at = shown.findIndex((item) => item.id === last?.id);
    let end = at;
    while (end >= 0 && (shown[end + 1]?.depth ?? 0) > (last?.depth ?? 0)) end += 1;
    return { after: shown[end]?.id };
  })();
  return (
    <div>
      <Button
        type="button"
        variant="ghost"
        onClick={() => navigate("/bookmarks")}
        className="mt-5 mb-1.5 h-auto justify-start rounded-md pr-3 pl-2.5 text-ui-sm font-normal text-muted-foreground hover:bg-transparent hover:text-foreground"
        title={t("bookmarks.manage")}
      >
        {t("bookmarks.title")}
      </Button>
      {/* A long tree scrolls here, inside its section, and leaves the rest of the navigation where it is. */}
      <div
        ref={tree}
        role="tree"
        aria-label={t("bookmarks.title")}
        onKeyDown={onKeyDown}
        className={cn(NAV_LIST, "max-h-64 overflow-y-auto")}
      >
        {shown.map((entry) => {
          const depth = entry.depth ?? 0;
          const shared = {
            role: "treeitem",
            "aria-level": depth + 1,
            "aria-keyshortcuts": "Alt+ArrowUp Alt+ArrowDown",
            "aria-describedby": HINT,
            "data-bookmark": entry.id,
            tabIndex: entry.id === tabStop ? 0 : -1,
            onFocus: () => setFocused(entry.id),
            // The navigation's own row: its height, padding and touch target; only the indent is the tree's.
            className: cn(linkClass, "w-full min-w-0 justify-start text-left font-normal"),
            // The right padding keeps the name clear of the grip.
            style: { paddingLeft: `${0.625 + depth * 0.875}rem`, paddingRight: "2.25rem" },
          } as const;
          const line = indicator.before === entry.id ? "before" : indicator.after === entry.id ? "after" : undefined;
          return (
            <div
              key={entry.id}
              role="none"
              data-drop={line}
              data-dragging={drag?.id === entry.id ? "yes" : undefined}
              className="group relative rounded-lg data-[dragging=yes]:opacity-50 data-[drop=after]:shadow-[inset_0_-2px_0_0_var(--color-primary)] data-[drop=before]:shadow-[inset_0_2px_0_0_var(--color-primary)]"
            >
              {entry.kind === "folder" ? (
                <Button
                  type="button"
                  variant="ghost"
                  {...shared}
                  aria-expanded={open.has(entry.id)}
                  onClick={() => setFolder(entry.id, !open.has(entry.id))}
                >
                  <ChevronRight aria-hidden className={cn("transition-transform", open.has(entry.id) && "rotate-90")} />
                  <Folder aria-hidden />
                  <span className="truncate">{entry.title}</span>
                </Button>
              ) : (
                <Button
                  type="button"
                  variant="ghost"
                  {...shared}
                  title={entry.url ?? undefined}
                  onClick={() => openBookmark(entry.url)}
                >
                  {icon(entry)}
                  <span className="truncate">{entry.title}</span>
                </Button>
              )}
              {/* The grip is for a pointer or a finger (touch-none: the drag never scrolls the page); the keyboard
                  moves entries with Alt and the arrows, so it is no tab stop and hidden from screen readers. */}
              <span
                aria-hidden
                data-bookmark-grip={entry.id}
                {...grip(entry)}
                className="absolute inset-y-0 right-0 flex w-9 cursor-grab touch-none items-center justify-center rounded-lg text-muted-foreground opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100 data-[active=yes]:cursor-grabbing [&_svg]:size-4"
                data-active={drag?.id === entry.id ? "yes" : undefined}
              >
                <GripVertical />
              </span>
            </div>
          );
        })}
      </div>
      <p id={HINT} className="sr-only">
        {t("bookmarks.reorderHint")}
      </p>
      <p role="status" aria-live="polite" data-bookmarks-said className="sr-only">
        {said}
      </p>
    </div>
  );
}
