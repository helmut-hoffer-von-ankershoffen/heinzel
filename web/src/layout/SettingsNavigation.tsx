import { ArrowUpRight, ChevronRight, SlidersHorizontal } from "lucide-react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { type Page, SETTINGS_GROUPS } from "./settingsSections";

type Pages = { pages: Page[]; onOpen: (page: string) => void };
export type Location = { title: string; open: () => void };

/** Terms can arrive in any order, including key names copied from the CLI. */
export function matchesSettings(query: string, text: string) {
  const words = (value: string) => value.toLocaleLowerCase().replace(/[._-]+/g, " ");
  const haystack = words(text);
  return words(query)
    .split(/\s+/)
    .filter(Boolean)
    .every((word) => haystack.includes(word));
}

export function ScopeHeading({ title, className }: { title: string; className?: string }) {
  return <h3 className={cn("mb-2 border-b border-border pb-2 text-ui font-medium", className)}>{title}</h3>;
}

const row =
  "flex h-auto min-h-9 w-full items-center justify-start gap-2.5 whitespace-normal rounded-lg px-2.5 py-1.5 text-left text-ui hover:bg-accent/70 pointer-coarse:min-h-11 [&_svg]:size-(--icon) [&_svg]:shrink-0 [&_svg]:text-icon";

export function SettingsNavigation({
  current,
  pages,
  onOpen,
  searching,
}: Pages & { current: string; searching: boolean }) {
  return (
    <nav
      aria-label={t("settings.title")}
      className={
        current
          ? cn(
              "shrink-0 bg-card max-sm:border-b max-sm:border-border sm:w-56 sm:overflow-y-auto",
              searching && "max-sm:hidden",
            )
          : "hidden"
      }
    >
      <label className={cn("block px-4 py-2 sm:hidden", searching && "hidden")}>
        <span className="sr-only">{t("settings.page")}</span>
        <select
          aria-label={t("settings.page")}
          className="min-h-11 w-full min-w-0 max-w-full rounded-lg border border-border bg-input px-2 pr-8 text-base"
          value={current}
          onChange={(event) => onOpen(event.target.value)}
        >
          <option value="">{t("settings.allPages")}</option>
          {SETTINGS_GROUPS.map(([id, label]) => (
            <optgroup key={id} label={t(label)}>
              {pages
                .filter((page) => page.heading === id)
                .map((page) => (
                  <option key={page.id} value={page.id}>
                    {page.title}
                  </option>
                ))}
            </optgroup>
          ))}
        </select>
      </label>
      <div className="space-y-3 px-2 py-3 max-sm:hidden">
        <Button type="button" variant="ghost" className={row} onClick={() => onOpen("")}>
          <SlidersHorizontal aria-hidden />
          {t("settings.allPages")}
        </Button>
        {SETTINGS_GROUPS.map(([id, label]) => (
          <section key={id} aria-label={t(label)}>
            <p className="mb-1 px-2.5 text-ui-sm font-medium text-muted-foreground">{t(label)}</p>
            {pages
              .filter((page) => page.heading === id)
              .map((page) => {
                const active = page.id === current && !searching;
                return (
                  <Button
                    key={page.id}
                    type="button"
                    variant="ghost"
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      row,
                      active && "bg-accent font-medium text-accent-foreground [&_svg]:text-accent-foreground",
                    )}
                    onClick={() => onOpen(page.id)}
                  >
                    <page.icon aria-hidden />
                    {page.title}
                  </Button>
                );
              })}
          </section>
        ))}
      </div>
    </nav>
  );
}

export function SettingsOverview({ pages, onOpen }: Pages) {
  return (
    <div className="mx-auto grid max-w-4xl items-start gap-4 sm:grid-cols-2">
      {SETTINGS_GROUPS.map(([id, label]) => (
        <section key={id} aria-label={t(label)} className="min-w-0">
          <h3 className="mb-1 px-1 text-ui font-semibold">{t(label)}</h3>
          <ul className="divide-y divide-border rounded-xl border border-border bg-card px-2 py-1">
            {pages
              .filter((page) => page.heading === id)
              .map((page) => (
                <li key={page.id}>
                  <Button type="button" variant="ghost" className={row} onClick={() => onOpen(page.id)}>
                    <page.icon aria-hidden />
                    <span className="min-w-0 flex-1">{page.title}</span>
                    <ChevronRight aria-hidden className="ml-auto" />
                  </Button>
                </li>
              ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

export function SettingLocation({ title, location }: { title: string; location: Location }) {
  return (
    <Button
      type="button"
      variant="ghost"
      aria-label={t("settings.openSetting", { setting: title, page: location.title })}
      className="mt-1 inline-flex items-center gap-1.5 rounded-md bg-muted px-2 py-1 text-xs text-muted-foreground hover:bg-accent hover:text-accent-foreground pointer-coarse:min-h-11"
      onClick={location.open}
    >
      {location.title}
      <ArrowUpRight aria-hidden className="size-3" />
    </Button>
  );
}
