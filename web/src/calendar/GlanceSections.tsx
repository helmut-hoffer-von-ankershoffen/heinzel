// The plugins' sections beside the meetings (design v3, 3.6 and 7.2): every widget that declares `menu_bar` is a section,
// drawn with the Today card's own body. In the app's sidebar they are the foldable "At a glance" group; in the menu bar
// window they are the third column, in the order and with the switches the Mac keeps.
import { ArrowUpRight, ChevronDown, ChevronRight } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { type MenuBarWidget, MenuBarWidgetBody, useMenuBarWidgets } from "@/components/Contributions";
import { PaneAction } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { postToHost } from "@/layout/menuBarHost";
import { cn } from "@/lib/utils";

const HEIGHT = { small: "max-h-[120px]", medium: "max-h-[240px]", wide: "max-h-[360px]" } as const;
const FOLD_KEY = "hz.calendar.glance";

/** The first widget of each plugin is on by default, the others off, so Weather shows one card, not two. */
export function defaultIds(entries: MenuBarWidget[]): string[] {
  const seen = new Set<string>();
  return entries.flatMap((entry) => {
    const owner = entry.plugin ?? entry.module;
    if (seen.has(owner)) return [];
    seen.add(owner);
    return [entry.id];
  });
}

const titleOf = (entry: MenuBarWidget) =>
  entry.title || (entry.widget && "title" in entry.widget ? entry.widget.title : entry.id);

/** The sections, cut at their declared height with a fade and a link into the app; a widget with a page opens it. */
export function PluginSection({
  entry,
  updatedAt,
  onOpen,
  onDetail,
}: {
  entry: MenuBarWidget;
  updatedAt: number;
  onOpen: () => void;
  /** Opens the widget's detail page (`entry.detail`), as the Today card's Open button does. */
  onDetail: (path: string) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [cut, setCut] = useState(false);
  useLayoutEffect(() => {
    const node = box.current;
    if (!node) return;
    const measure = () => setCut(node.scrollHeight > node.clientHeight + 1);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  });
  if (entry.problem) return null;
  const title = titleOf(entry);
  const detail = entry.detail;
  return (
    <section aria-label={title} className="space-y-1.5" data-section={entry.id}>
      <div className="flex items-center justify-between gap-2 text-[13px] font-medium tracking-wide uppercase">
        <span className="min-w-0 break-words">{title}</span>
        <span className="flex shrink-0 items-center gap-1">
          {entry.plugin && (
            <span className="font-normal tracking-normal text-muted-foreground normal-case">
              {t("calendar.glance.from", { plugin: entry.plugin.replace(/^heinzel-/, "") })}
            </span>
          )}
          {detail && (
            <PaneAction ghost icon={ArrowUpRight} data-widget-open="" onClick={() => onDetail(detail.path)}>
              {t("today.openDetail", { title })}
            </PaneAction>
          )}
        </span>
      </div>
      <div className="relative rounded-xl border border-border bg-card p-3">
        <div ref={box} className={cn("overflow-hidden", HEIGHT[entry.menu_bar ?? "medium"])}>
          <MenuBarWidgetBody entry={entry} updatedAt={updatedAt} />
        </div>
        {cut && (
          <>
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-x-3 bottom-9 h-8 bg-gradient-to-t from-card to-transparent"
            />
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="mt-1 -ml-2 pointer-coarse:min-h-11"
              onClick={onOpen}
            >
              {t("calendar.glance.openInApp")}
            </Button>
          </>
        )}
      </div>
    </section>
  );
}

/** The sections `ids` names (the window), or every default one (the app's sidebar), in the workspace's order. */
export function GlanceSections({
  ids,
  onOpen,
  onDetail,
}: {
  ids?: string[];
  onOpen: () => void;
  onDetail: (path: string) => void;
}) {
  const { entries, updatedAt } = useMenuBarWidgets();
  const shown = ids
    ? ids.flatMap((id) => entries.filter((entry) => entry.id === id))
    : entries.filter((e) => defaultIds(entries).includes(e.id));
  if (shown.length === 0) return null;
  return (
    <div className="space-y-3">
      {shown.map((entry) => (
        <PluginSection key={entry.id} entry={entry} updatedAt={updatedAt} onOpen={onOpen} onDetail={onDetail} />
      ))}
    </div>
  );
}

/** The sidebar's foldable group; open on desktop, folded on a phone, and it remembers what the person chose. */
export function GlanceGroup({
  onOpen,
  onDetail,
  phone,
}: {
  onOpen: () => void;
  onDetail: (path: string) => void;
  phone: boolean;
}) {
  const { entries } = useMenuBarWidgets();
  const [open, setOpen] = useState(() => {
    const saved = localStorage.getItem(FOLD_KEY);
    return saved ? saved === "open" : !phone;
  });
  if (defaultIds(entries).length === 0) return null;
  const toggle = () => {
    localStorage.setItem(FOLD_KEY, open ? "closed" : "open");
    setOpen(!open);
  };
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <section aria-label={t("calendar.glance.title")} className="space-y-2 pt-1">
      <Button
        type="button"
        variant="ghost"
        size="sm"
        aria-expanded={open}
        className="-ml-2 w-full justify-between text-[13px] tracking-wide uppercase pointer-coarse:min-h-11"
        onClick={toggle}
      >
        {t("calendar.glance.title")}
        <Chevron aria-hidden="true" />
      </Button>
      {open && <GlanceSections onOpen={onOpen} onDetail={onDetail} />}
    </section>
  );
}

export const openToday = () => postToHost({ type: "open", path: "/" });
