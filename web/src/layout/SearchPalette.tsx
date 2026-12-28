// ⌘K: one search over the navigation, every setting, every contract and every asset type. A native <dialog>
// (focus trap, Escape, inert background) rather than a library one: those inject <style>, which the CSP refuses.
import { X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { type MenuAction, requestMenuAction } from "@/about/menu";
import { useConfig, useContracts, useExpert, usePlaybooks } from "@/api/queries";
import { Gnome } from "@/components/Gnome";
import { Button } from "@/components/ui/button";
import { POINT_KEY, SUGGESTIONS, usePointReady } from "@/features/point/entry";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { contractPath, listed, sections, visibleSections } from "./navigation";
import { type JsonSchema, unwrap } from "./settingSchema";
import { inWords } from "./settingsSections";

type Entry = {
  label: string;
  hint: string;
  to: string;
  /** Found by this too, but not shown: a setting's name in the files. */
  key?: string;
  /** Opens a pane of the shell instead of a page. */
  action?: MenuAction;
};

function useEntries(): Entry[] {
  const config = useConfig();
  const contracts = useContracts();
  const playbooks = usePlaybooks();
  const expert = useExpert();
  const suggest = usePointReady();
  return useMemo(() => {
    // Today and Doctor are screens the navigation reaches by the home button and the account menu, not as rows.
    const entries: Entry[] = [
      { label: t("nav.home"), hint: "", to: "/" },
      { label: t("doctor.title"), hint: "", to: "/doctor" },
      { label: t("calendar.openCalendar"), hint: "", to: "", action: "calendar" },
      { label: t("notify.title"), hint: "", to: "", action: "notifications" },
    ];
    if (suggest)
      entries.push(
        { label: t("point.start"), hint: POINT_KEY, to: "", action: "suggest" },
        { label: t("point.list"), hint: "", to: SUGGESTIONS },
      );
    // The same screens the navigation lists: outside expert mode, the everyday ones (ADR 0041).
    for (const section of visibleSections(sections, expert.data)) {
      if (section.to) entries.push({ label: t(section.label), hint: "", to: section.to });
      for (const item of section.items) entries.push({ label: t(item.label), hint: t(section.label), to: item.to });
    }
    entries.push({ key: t("mine.words"), label: t("nav.profile"), hint: "", to: "/profile" });
    for (const contract of contracts.data?.heinzelmaennchen ?? []) {
      const qualified = `${contract.namespace}:${contract.name}`;
      entries.push({ label: contract.title ?? contract.name, hint: qualified, to: contractPath(qualified) });
    }
    for (const setting of config.data?.settings ?? []) {
      const key = `${setting.section}.${setting.key}`;
      const title = unwrap((setting.json_schema ?? undefined) as JsonSchema | undefined)?.title ?? inWords(setting.key);
      entries.push({ key, label: title, hint: setting.description, to: `?settings=&q=${encodeURIComponent(key)}` });
    }
    const assetTypes = listed("heinzel:playbooks", expert.data) ? (playbooks.data?.playbooks ?? []) : [];
    for (const playbook of assetTypes) {
      for (const asset of playbook.assets) {
        entries.push({
          label: asset.name,
          hint: asset.description,
          to: `/inventory/types#${encodeURIComponent(asset.name)}`,
        });
      }
    }
    return entries;
  }, [config.data, contracts.data, playbooks.data, expert.data, suggest]);
}

export function SearchPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const navigate = useNavigate();
  const entries = useEntries();
  const needle = query.trim().toLowerCase();
  const matches = (
    needle
      ? entries.filter((entry) => `${entry.label} ${entry.hint} ${entry.key ?? ""}`.toLowerCase().includes(needle))
      : entries
  ).slice(0, 50);
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open && !element.open) element.showModal?.();
    if (!open && element.open) element.close?.();
  }, [open]);
  const go = (entry: Entry | undefined) => {
    if (!entry) return;
    onOpenChange(false);
    setQuery("");
    if (entry.action) requestMenuAction(entry.action);
    else navigate(entry.to);
  };
  return (
    <dialog
      ref={dialog}
      aria-label={t("search.label")}
      // The browser says "closed" a frame late: by then the search may be open again.
      onClose={(event) => onOpenChange(event.currentTarget.open)}
      onCancel={() => onOpenChange(false)}
      // A click on the backdrop lands on the <dialog> itself, outside the box it draws: that closes it.
      onMouseDown={(event) => {
        if (event.target !== event.currentTarget) return;
        const box = event.currentTarget.getBoundingClientRect();
        const inside =
          event.clientX >= box.left &&
          event.clientX <= box.right &&
          event.clientY >= box.top &&
          event.clientY <= box.bottom;
        if (!inside || box.width === 0) onOpenChange(false);
      }}
      className="search-dialog open:flex max-h-[calc(var(--hz-viewport-height,100dvh)-2rem)] w-[min(36rem,calc(var(--hz-viewport-width,100vw)-2rem))] flex-col overflow-hidden rounded-xl border border-border bg-popover p-0 text-foreground shadow-2xl backdrop:bg-black/40"
    >
      {open && (
        <>
          <div className="relative">
            <input
              ref={input}
              autoFocus
              role="combobox"
              aria-expanded
              aria-controls="search-results"
              aria-activedescendant={matches[active] ? `search-${active}` : undefined}
              aria-label={t("search.label")}
              placeholder={t("search.placeholder")}
              className={cn(
                "w-full border-b border-border bg-transparent px-4 py-3 outline-none focus-visible:shadow-[inset_0_-2px_0_var(--color-ring)] focus-visible:outline-none",
                query && "pr-14",
              )}
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setActive(0);
              }}
              onKeyDown={(event) => {
                if (event.key === "ArrowDown") setActive((index) => Math.min(index + 1, matches.length - 1));
                if (event.key === "ArrowUp") setActive((index) => Math.max(index - 1, 0));
                if (event.key === "Enter") go(matches[active]);
              }}
            />
            {query && (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="absolute inset-y-0 right-1 my-auto size-11"
                aria-label={t("search.clear")}
                title={t("search.clear")}
                onClick={() => {
                  setQuery("");
                  setActive(0);
                  input.current?.focus();
                }}
              >
                <X aria-hidden />
              </Button>
            )}
          </div>
          <div
            id="search-results"
            role="listbox"
            aria-label={t("search.label")}
            className="min-h-0 max-h-80 overflow-x-hidden overflow-y-auto p-1"
          >
            {matches.length === 0 && (
              <div role="presentation" className="flex items-center gap-3 p-3">
                <Gnome state="thinking" view="bust" />
                <p className="text-sm text-muted-foreground">{t("search.none")}</p>
              </div>
            )}
            {matches.map((entry, index) => (
              <div
                key={`${entry.to}-${entry.label}`}
                id={`search-${index}`}
                role="option"
                tabIndex={-1}
                aria-selected={index === active}
                className={cn(
                  "flex min-w-0 cursor-pointer items-baseline rounded-lg px-3 py-2 text-sm",
                  index === active && "bg-accent",
                )}
                onMouseEnter={() => setActive(index)}
                onClick={() => go(entry)}
                onKeyDown={() => undefined}
              >
                <span className="shrink-0 font-medium">{entry.label}</span>
                {entry.hint && (
                  <span className="ml-2 min-w-0 truncate text-xs text-muted-foreground">{entry.hint}</span>
                )}
              </div>
            ))}
          </div>
        </>
      )}
    </dialog>
  );
}
