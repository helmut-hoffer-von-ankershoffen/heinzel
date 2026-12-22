// The presentation contract for built-in and future contributed panels: one selected view, stable mounted contents.
import { type ReactNode, useId, useLayoutEffect, useRef } from "react";
import type { AppIcon } from "@/components/PluginIcon";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

export type WorkspacePanel = { id: string; title: string; icon?: AppIcon; content: ReactNode; scrollable?: boolean };

type Props = { panels: WorkspacePanel[]; active: string; onSelect: (id: string) => void; flowing?: boolean };

/** Reveal a tab horizontally without moving the workspace's vertical scroll position. */
function revealTab(tab: HTMLButtonElement | undefined) {
  const list = tab?.parentElement;
  if (!tab || !list) return;
  const box = tab.getBoundingClientRect();
  const bounds = list.getBoundingClientRect();
  if (box.left < bounds.left) list.scrollLeft += box.left - bounds.left;
  else if (box.right > bounds.right) list.scrollLeft += box.right - bounds.right;
}

export function WorkspacePanels({ panels, active, onSelect, flowing = false }: Props) {
  const prefix = useId();
  const tabs = useRef(new Map<string, HTMLButtonElement>());
  const previous = useRef<string | undefined>(undefined);
  const selected = panels.some((panel) => panel.id === active) ? active : panels[0]?.id;
  useLayoutEffect(() => {
    if (previous.current === selected) return;
    if (selected) {
      revealTab(tabs.current.get(selected));
      if (
        previous.current &&
        !panels.some((panel) => panel.id === previous.current) &&
        document.activeElement === document.body
      )
        tabs.current.get(selected)?.focus({ preventScroll: true });
    }
    previous.current = selected;
  }, [selected, panels]);
  return (
    <>
      {panels.length > 1 && (
        <div
          role="tablist"
          aria-label={t("workspace.panels")}
          className="workspace-tabs flex min-w-0 shrink-0 gap-1 overflow-x-auto border-b border-border px-2 py-1"
        >
          {panels.map((panel, index) => (
            <button
              key={panel.id}
              type="button"
              role="tab"
              ref={(element) => {
                if (element) tabs.current.set(panel.id, element);
                else tabs.current.delete(panel.id);
              }}
              id={`${prefix}-${panel.id}-tab`}
              aria-controls={`${prefix}-${panel.id}`}
              aria-selected={panel.id === selected}
              tabIndex={panel.id === selected ? 0 : -1}
              onClick={() => onSelect(panel.id)}
              onKeyDown={(event) => {
                const next =
                  event.key === "ArrowRight"
                    ? (index + 1) % panels.length
                    : event.key === "ArrowLeft"
                      ? (index + panels.length - 1) % panels.length
                      : event.key === "Home"
                        ? 0
                        : event.key === "End"
                          ? panels.length - 1
                          : null;
                const target = next === null ? undefined : panels[next];
                if (!target) return;
                event.preventDefault();
                onSelect(target.id);
                tabs.current.get(target.id)?.focus({ preventScroll: true });
                revealTab(tabs.current.get(target.id));
              }}
              className={cn(
                "flex min-h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-3 text-ui-sm hover:bg-accent",
                panel.id === selected ? "bg-accent text-accent-foreground" : "text-muted-foreground",
              )}
            >
              {panel.icon && <panel.icon aria-hidden />}
              {panel.title}
            </button>
          ))}
        </div>
      )}
      {panels.map((panel) => (
        <div
          key={panel.id}
          role="tabpanel"
          id={`${prefix}-${panel.id}`}
          aria-labelledby={panels.length > 1 ? `${prefix}-${panel.id}-tab` : undefined}
          aria-label={panels.length === 1 ? panel.title : undefined}
          hidden={panel.id !== selected}
          className={cn(
            // Clip, not scroll: a page or contributed panel wider than the column stays put instead of panning sideways.
            "min-w-0 overflow-x-clip",
            flowing && panel.id !== "browser"
              ? panel.scrollable || panel.id === "page"
                ? "shrink-0"
                : // Shrinks to the room above the footer (a phone in landscape); below 10rem the workspace scrolls instead.
                  "h-[min(36rem,75dvh)] min-h-40 shrink overflow-hidden"
              : "min-h-0 flex-1 overflow-hidden",
            panel.id !== selected && "hidden",
          )}
        >
          {panel.content}
        </div>
      ))}
    </>
  );
}
