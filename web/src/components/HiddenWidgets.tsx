// Today widgets a person hid (the X on a card), and the way back: `hz system ui hide|show <id> --slot today` is the one
// operation behind the X, Undo, Restore and the CLI, so every head shows the same list (ADR 0056); `hz system ui
// restore` is Restore all on every head, one write. Hiding only takes the card off Today; the module behind it keeps running.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { EyeOff, RotateCcw, Undo2 } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { api, unwrap } from "@/api/client";
import { AnchoredPopover } from "@/components/AnchoredPopover";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";

export type HiddenWidget = { id: string; title: string; module: string };

/** The widgets the person hid from Today (on by default, off now), and the calls that hide and bring them back. */
export function useWidgetVisibility() {
  const queries = useQueryClient();
  const list = useQuery({
    queryKey: ["ui", "list"],
    queryFn: () => unwrap(api.GET("/system/ui/list")),
    retry: false,
  });
  // The same list the Today cards read: a hidden widget is named as its card was, not by its id.
  const widgets = useQuery({
    queryKey: ["ui", "widgets"],
    queryFn: () => unwrap(api.GET("/system/ui/widgets", { params: { query: {} } })),
    retry: false,
  });
  const shownAs = new Map(
    (widgets.data ?? []).flatMap(({ id, widget }) =>
      widget ? [[id, "title" in widget ? widget.title : widget.label] as const] : [],
    ),
  );
  // A widget that took over a retired id (a renamed or merged card) owns that id's choices: the retired id is never
  // listed beside it, and a call for it goes to the widget that replaced it.
  const replacedBy = new Map(
    (list.data ?? []).flatMap(({ id, replaces }) => (replaces ?? []).map((old) => [old, id] as const)),
  );
  const current = (id: string) => replacedBy.get(id) ?? id;
  const hidden: HiddenWidget[] = (list.data ?? [])
    .filter((info) => info.kind === "widget" && info.slots.today === false && info.defaults.today !== false)
    .filter((info) => !replacedBy.has(info.id))
    .map(({ id, title, module }) => ({ id, title: shownAs.get(id) ?? title, module }));
  const set = async (ids: string[], shown: boolean) => {
    // One at a time: each call rewrites the same user file.
    for (const item of [...new Set(ids.map(current))]) {
      await unwrap(
        api.POST(shown ? "/system/ui/show" : "/system/ui/hide", { params: { query: { item, slot: "today" } } }),
      );
    }
    await queries.invalidateQueries({ queryKey: ["ui"] });
  };
  // Restore all is one write on the server, so it never stops half done.
  const restoreAll = async () => {
    await unwrap(api.POST("/system/ui/restore", { params: { query: { slot: "today" } } }));
    await queries.invalidateQueries({ queryKey: ["ui"] });
  };
  return {
    hidden,
    hide: (id: string) => set([id], false),
    restore: (ids: string[]) => set(ids, true),
    restoreAll,
  };
}

/** Takes away the line that shows now. */
let lineShown: (() => void) | null = null;

/** The one line at the foot of Today; it goes by itself, or when the next one comes: one line at a time. */
function TodayLine({ role, onDone, children }: { role: "status" | "alert"; onDone: () => void; children: ReactNode }) {
  const done = useRef(onDone);
  done.current = onDone;
  useEffect(() => {
    const go = () => done.current();
    lineShown?.();
    lineShown = go;
    return () => {
      if (lineShown === go) lineShown = null;
    };
  }, []);
  useEffect(() => {
    const timer = window.setTimeout(onDone, 8000);
    return () => window.clearTimeout(timer);
  }, [onDone]);
  return (
    <div
      role={role}
      className="fixed bottom-16 left-1/2 z-(--layer-popover) flex w-max max-w-[calc(100vw-1rem)] -translate-x-1/2 items-center gap-2 rounded-xl border border-border bg-popover p-1.5 pl-3 text-sm shadow-xl"
    >
      {children}
    </div>
  );
}

/** "Hidden. Undo" right after hiding. */
export function HideToast({ onUndo, onDone }: { onUndo: () => void; onDone: () => void }) {
  return (
    <TodayLine role="status" onDone={onDone}>
      <span>{t("today.hidden")}</span>
      <PaneActions className="mt-0 border-t-0 p-0">
        <PaneAction key="undo" icon={Undo2} onClick={onUndo}>
          {t("today.undo")}
        </PaneAction>
      </PaneActions>
    </TodayLine>
  );
}

/** A refused hide is said: a card that springs back without a word looks like a broken X. */
export function HideFailed({ title, onDone }: { title: string; onDone: () => void }) {
  return (
    <TodayLine role="alert" onDone={onDone}>
      <span className="py-1 pr-2">{t("today.hideFailed", { title })}</span>
    </TodayLine>
  );
}

/** The header control: only there while something is hidden; opens the list with a Restore per widget and Restore all. */
export function HiddenWidgets({
  hidden,
  restore,
  restoreAll,
}: {
  hidden: HiddenWidget[];
  restore: (ids: string[]) => Promise<void>;
  restoreAll: () => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const anchor = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (event: Event) => {
      if (event.target instanceof Node && !anchor.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, [open]);
  useEffect(() => {
    if (hidden.length) return;
    setOpen(false);
    // The last one came back and took its button with it: the focus goes to the page, not to nowhere.
    const lost = document.activeElement === null || document.activeElement === document.body;
    if (open && lost) document.getElementById("content")?.focus();
  }, [hidden.length, open]);
  if (!hidden.length) return null;
  return (
    <span ref={anchor} className="relative ml-auto inline-flex">
      <PaneAction ghost icon={EyeOff} aria-expanded={open} aria-haspopup="dialog" onClick={() => setOpen(!open)}>
        {t("today.hiddenCount", { count: hidden.length })}
      </PaneAction>
      <span
        aria-hidden
        // At the bottom corner: the top one sat under the header's mascot, which reaches below the header line.
        className="pointer-events-none absolute -right-1 -bottom-1 flex size-4 items-center justify-center rounded-full bg-primary text-[10px] text-primary-foreground tabular-nums"
      >
        {hidden.length}
      </span>
      {open && (
        <AnchoredPopover
          anchor={anchor}
          role="dialog"
          aria-label={t("today.hiddenWidgets")}
          into="first"
          onClose={() => setOpen(false)}
          className="w-72"
        >
          <h2 className="px-1.5 pt-1 text-sm font-medium">{t("today.hiddenWidgets")}</h2>
          <p className="px-1.5 pb-1 text-xs text-muted-foreground">{t("today.hiddenHelp")}</p>
          <ul>
            {hidden.map((widget) => (
              <li key={widget.id} className="flex items-center gap-2 px-1.5 py-1 text-sm">
                <span className="min-w-0 flex-1">
                  <span className="block truncate">{widget.title}</span>
                  <span className="block truncate text-xs text-muted-foreground">{widget.module}</span>
                </span>
                <div data-pane-chrome="" className="flex shrink-0 items-center">
                  <PaneAction ghost icon={Undo2} onClick={() => void restore([widget.id])}>
                    {t("today.restore", { title: widget.title })}
                  </PaneAction>
                </div>
              </li>
            ))}
          </ul>
          <PaneActions>
            <PaneAction key="all" icon={RotateCcw} onClick={() => void restoreAll()}>
              {t("today.restoreAll")}
            </PaneAction>
          </PaneActions>
        </AnchoredPopover>
      )}
    </span>
  );
}

/** The control for the Today page, which keeps its own list of hidden widgets in step with the cards. */
export function TodayHiddenWidgets() {
  const { hidden, restore, restoreAll } = useWidgetVisibility();
  return <HiddenWidgets hidden={hidden} restore={restore} restoreAll={restoreAll} />;
}
