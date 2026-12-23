// Settings > Browser > Sign-ins from Chrome (ADR 0173): the person's own import, one ticked site at a time, and the
// undo per site. The API refuses everyone but the signed-in person; values never reach this page, only sites and counts.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Trash2, X } from "lucide-react";
import { useId, useMemo, useRef, useState } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { type MessageKey, t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { compareCodeUnits } from "@/lib/sort";

type Site = components["schemas"]["CookieSite"];
const BADGE: Record<NonNullable<Site["category"]>, MessageKey> = {
  email: "cookies.email",
  money: "cookies.money",
  "sign-in": "cookies.signIn",
};

const cookies = (count: number) => (count === 1 ? t("cookies.countOne") : t("cookies.count", { count }));
const reason = (error: unknown) => (error instanceof Error ? error.message : String(error));

export function ChromeCookies() {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<{ text: string; failed: boolean } | null>(null);
  const profiles = useQuery({
    queryKey: keys.ui.browserCookies.profiles,
    queryFn: () => unwrap(api.GET("/ui/browser/cookie/profiles")),
  });
  const imported = useQuery({
    queryKey: keys.ui.browserCookies.imported,
    queryFn: () => unwrap(api.GET("/ui/browser/cookie/imported")),
  });
  // A failed read of Chrome's profiles is told, never a section that is simply missing.
  if (profiles.isError)
    return (
      <section aria-label={t("cookies.title")} className="flex flex-col items-start gap-2 text-sm">
        <h3 className="font-medium">{t("cookies.title")}</h3>
        <p role="alert">{t("cookies.readFailed", { reason: reason(profiles.error) })}</p>
      </section>
    );
  if (!profiles.data) return null;
  // Only the Mac app imports: without it nothing can take the cookies, so say so before any pick.
  const desktop = profiles.data.desktop !== false;
  const sites = imported.data?.sites ?? [];
  const remove = async (site: string) => {
    setStatus(null);
    try {
      await unwrap(api.POST("/ui/browser/cookie/remove", { body: { site: [site], every: false } }));
      setStatus({ text: t("cookies.removed", { site }), failed: false });
    } catch (error) {
      setStatus({ text: t("cookies.removeFailed", { site, reason: reason(error) }), failed: true });
    }
    await client.invalidateQueries({ queryKey: keys.ui.browserCookies.imported });
  };
  return (
    <section aria-label={t("cookies.title")} className="flex flex-col items-start gap-2 text-sm">
      <h3 className="font-medium">{t("cookies.title")}</h3>
      {profiles.data.supported ? (
        <>
          <p className="text-muted-foreground">
            {sites.length === 1
              ? t("cookies.one")
              : sites.length
                ? t("cookies.some", { count: sites.length })
                : t("cookies.none")}
          </p>
          <Button type="button" variant="outline" disabled={!desktop} onClick={() => setOpen(true)}>
            {t("cookies.import")}
          </Button>
          {!desktop && <p className="text-muted-foreground">{t("cookies.needsDesktop")}</p>}
          {sites.length > 0 && <p className="text-muted-foreground">{t("cookies.python")}</p>}
        </>
      ) : (
        <p className="text-muted-foreground" title={profiles.data.reason ?? undefined}>
          {t("cookies.unavailable")}
        </p>
      )}
      {sites.length > 0 && (
        <ul aria-label={t("cookies.title")} className="flex w-full flex-col gap-1">
          {sites.map((item) => (
            <li key={item.site} className="flex items-center gap-2">
              <span className="font-medium">{item.site}</span>
              <span className="text-muted-foreground">{cookies(item.cookies)}</span>
              <span className="ml-auto">
                <PaneAction ghost destructive icon={Trash2} onClick={() => void remove(item.site)}>
                  {t("cookies.remove", { site: item.site })}
                </PaneAction>
              </span>
            </li>
          ))}
        </ul>
      )}
      {status && (status.failed ? <p role="alert">{status.text}</p> : <output>{status.text}</output>)}
      {open && (
        <ImportDialog
          profiles={profiles.data.profiles ?? []}
          onClose={(text) => {
            setOpen(false);
            if (text) setStatus({ text, failed: false });
            void client.invalidateQueries({ queryKey: keys.ui.browserCookies.imported });
          }}
        />
      )}
    </section>
  );
}

function ImportDialog({
  profiles,
  onClose,
}: {
  profiles: components["schemas"]["ChromeProfileInfo"][];
  onClose: (done?: string) => void;
}) {
  const titleId = useId();
  const profileId = useId();
  const filterId = useId();
  const [profile, setProfile] = useState(profiles[0]?.id ?? "Default");
  const [filter, setFilter] = useState("");
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const [running, setRunning] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const preview = useQuery({
    queryKey: keys.ui.browserCookies.preview(profile),
    queryFn: () => unwrap(api.GET("/ui/browser/cookie/preview", { params: { query: { profile } } })),
  });
  const all = preview.data?.sites ?? [];
  const shown = useMemo(() => all.filter((item) => item.site.includes(filter.trim().toLowerCase())), [all, filter]);
  const toggle = (site: string, on: boolean) =>
    setChosen((current) => {
      const next = new Set(current);
      if (on) next.add(site);
      else next.delete(site);
      return next;
    });
  const run = async () => {
    if (!chosen.size || running) return;
    setRunning(true);
    setFailure(null);
    try {
      const result = await unwrap(
        api.POST("/ui/browser/cookie/import", { body: { profile, site: [...chosen].sort(compareCodeUnits) } }),
      );
      const count = result.imported ?? 0;
      const sites = (result.sites ?? []).length;
      onClose(sites === 1 ? t("cookies.doneOne", { count }) : t("cookies.done", { count, sites }));
    } catch (error) {
      setFailure(t("cookies.failed", { reason: reason(error) }));
      setRunning(false);
    }
  };
  const box = useRef<HTMLDivElement>(null);
  usePaneFocus({ open: true, pane: box, onClose: () => !running && onClose() });
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: a click on the backdrop closes it; Escape and Cancel do for keyboards
    <div
      className="viewport-overlay fixed z-(--layer-modal) flex items-center justify-center bg-black/50 p-4"
      onMouseDown={() => !running && onClose()}
    >
      <div
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onMouseDown={(event) => event.stopPropagation()}
        className="flex max-h-[min(40rem,100%)] w-[min(32rem,100%)] flex-col overflow-hidden rounded-xl border border-border bg-popover shadow-2xl"
      >
        <header className="flex h-12 shrink-0 items-center border-b border-border pr-2 pl-5">
          <h2 id={titleId} className="text-ui font-medium">
            {t("cookies.dialogTitle")}
          </h2>
          <div data-pane-chrome="" className="ml-auto">
            <PaneAction ghost icon={X} onClick={() => !running && onClose()}>
              {t("settings.close")}
            </PaneAction>
          </div>
        </header>
        <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-5 py-4 text-sm">
          {profiles.length > 1 && (
            <label htmlFor={profileId} className="flex items-center gap-2">
              {t("cookies.profile")}
              <select
                id={profileId}
                value={profile}
                disabled={running}
                onChange={(event) => {
                  setProfile(event.target.value);
                  setChosen(new Set());
                }}
                className="rounded-md border border-border bg-background px-2 py-1"
              >
                {profiles.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <p className="text-muted-foreground">{t("cookies.note")}</p>
          <p className="text-muted-foreground">{t("cookies.python")}</p>
          {preview.isPending && <p>{t("cookies.loading")}</p>}
          {preview.isError && <p role="alert">{t("cookies.failed", { reason: reason(preview.error) })}</p>}
          {preview.data && all.length === 0 && <p>{t("cookies.empty")}</p>}
          {all.length > 0 && (
            <>
              <div className="flex items-center gap-2">
                <label htmlFor={filterId} className="sr-only">
                  {t("cookies.filter")}
                </label>
                <input
                  id={filterId}
                  type="search"
                  placeholder={t("cookies.filter")}
                  value={filter}
                  onChange={(event) => setFilter(event.target.value)}
                  className="min-w-0 flex-1 rounded-md border border-border bg-background px-2 py-1"
                />
                <Button
                  type="button"
                  variant="outline"
                  disabled={running}
                  onClick={() => setChosen(new Set(all.filter((item) => !item.category).map((item) => item.site)))}
                >
                  {t("cookies.selectAll")}
                </Button>
              </div>
              <output aria-live="polite">{t("cookies.selected", { selected: chosen.size, total: all.length })}</output>
              <ul aria-label={t("cookies.dialogTitle")} className="flex flex-col gap-1">
                {shown.map((item) => (
                  <li key={item.site}>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={chosen.has(item.site)}
                        disabled={running}
                        onChange={(event) => toggle(item.site, event.target.checked)}
                      />
                      <span className="font-medium">{item.site}</span>
                      <span className="text-muted-foreground">{cookies(item.cookies)}</span>
                      {item.category && (
                        <span className="rounded-full border border-border px-2 text-xs">
                          {t(BADGE[item.category])}
                        </span>
                      )}
                      {item.imported && <span className="text-xs text-muted-foreground">{t("cookies.imported")}</span>}
                    </label>
                  </li>
                ))}
              </ul>
            </>
          )}
          {running && <output>{t("cookies.running")}</output>}
          {failure && <p role="alert">{failure}</p>}
        </div>
        <div className="px-5 pb-4">
          <PaneActions words="all">
            <PaneAction primary icon={Download} onClick={() => void run()} disabled={!chosen.size || running}>
              {t("cookies.run")}
            </PaneAction>
            <PaneAction icon={X} onClick={() => onClose()} disabled={running}>
              {t("cookies.cancel")}
            </PaneAction>
          </PaneActions>
        </div>
      </div>
    </div>
  );
}
