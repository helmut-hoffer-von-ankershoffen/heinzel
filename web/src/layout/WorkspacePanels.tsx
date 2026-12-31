// The presentation contract for built-in and future contributed panels: one selected view, stable mounted contents.
import { type ReactNode, useId, useLayoutEffect, useRef } from "react";
import { type About, AboutNumbers } from "@/components/AboutNumbers";
import type { AppIcon } from "@/components/PluginIcon";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

export type WorkspacePanel = {
  id: string;
  title: string;
  icon?: AppIcon;
  content: ReactNode;
  scrollable?: boolean;
  /** Where the panel's numbers come from: a small (i) at the end of the tabs, or of its title when it is alone. */
  about?: About | null;
};

type Props = {
  panels: WorkspacePanel[];
  active: string;
  onSelect: (id: string) => void;
  flowing?: boolean;
  navigation?: ReactNode;
  /** The shown panel has the whole screen and its own way back: no tabs above it. */
  alone?: boolean;
};

/** Reveal a tab horizontally without moving the workspace's vertical scroll position. */
function revealTab(tab: HTMLButtonElement | undefined) {
  const list = tab?.parentElement;
  if (!tab || !list) return;
  const box = tab.getBoundingClientRect();
  const bounds = list.getBoundingClientRect();
  if (box.left < bounds.left) list.scrollLeft += box.left - bounds.left;
  else if (box.right > bounds.right) list.scrollLeft += box.right - bounds.right;
}

export function WorkspacePanels({ panels, active, onSelect, navigation, flowing = false, alone = false }: Props) {
  const prefix = useId();
  const tabs = useRef(new Map<string, HTMLButtonElement>());
  const previous = useRef<string | undefined>(undefined);
  const selected = panels.some((panel) => panel.id === active) ? active : panels[0]?.id;
  const shown = panels.find((panel) => panel.id === selected);
  const about = shown?.about;
  const tabbed = panels.length > 1;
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
      {/* Out of sight but there: a finger that pulls the chat up by this row would lose hold of it. */}
      {(tabbed || about) && (
        <div
          hidden={alone}
          className="workspace-tabs flex min-w-0 shrink-0 items-center border-b border-border px-2 py-1"
        >
          {navigation}
          {tabbed ? (
            <div
              role="tablist"
              aria-label={t("workspace.panels")}
              // Up to the row's edges, so what scrolls out of sight is cut there and a tab's focus ring is not.
              className={cn(
                "-my-1 -ml-2 flex min-w-0 flex-1 gap-1 overflow-x-auto py-1 pl-2",
                about ? "pr-1" : "-mr-2 pr-2",
              )}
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
          ) : (
            <span className="min-w-0 flex-1 truncate px-1.5 text-ui-sm font-medium">{shown?.title}</span>
          )}
          <AboutNumbers key={selected} about={about} />
        </div>
      )}
      {panels.map((panel) => (
        <div
          key={panel.id}
          role="tabpanel"
          id={`${prefix}-${panel.id}`}
          aria-labelledby={tabbed && !alone ? `${prefix}-${panel.id}-tab` : undefined}
          aria-label={tabbed && !alone ? undefined : panel.title}
          hidden={panel.id !== selected}
          className={cn(
            // Clip, not scroll: a page or contributed panel wider than the column stays put instead of panning sideways.
            "min-w-0 overflow-x-clip",
            flowing && panel.id !== "browser"
              ? panel.scrollable || panel.id === "page"
                ? "shrink-0"
                : // All the room under the tabs; below 10rem (a phone in landscape) the workspace scrolls instead.
                  "min-h-40 flex-1 overflow-hidden"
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
