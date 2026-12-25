// Settings > Browser > Sign-ins from Chrome (ADR 0173): the person's own import, one ticked site at a time, and the
// undo per site. The API refuses everyone but the signed-in person; values never reach this page, only sites and counts.
// Before any site is shown the Mac app asks the person in its own window, and macOS may ask too (ADR 0189). So opening
// this page looks at nothing (`status`); only the import dialog, which the person opens, asks for profiles and sites,
// once. The press gives this dialog a grant for five minutes. It stays in the dialog's memory and goes along in the body
// of the next request: hz keeps none, so whoever asks without it brings the question up again.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, RefreshCw, Trash2, X } from "lucide-react";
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
/** For a read that looks at Chrome's data: never repeated by a refresh, a reconnect or a failure, and never kept. */
const ONCE = { staleTime: "static", gcTime: 0, retry: false } as const;

export function ChromeCookies() {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<{ text: string; failed: boolean } | null>(null);
  const chrome = useQuery({
    queryKey: keys.ui.browserCookies.status,
    queryFn: () => unwrap(api.GET("/ui/browser/cookie/status")),
  });
  const imported = useQuery({
    queryKey: keys.ui.browserCookies.imported,
    queryFn: () => unwrap(api.GET("/ui/browser/cookie/imported")),
  });
  // A failed read is told, never a section that is simply missing.
  if (chrome.isError)
    return (
      <section aria-label={t("cookies.title")} className="flex flex-col items-start gap-2 text-sm">
        <h3 className="font-medium">{t("cookies.title")}</h3>
        <p role="alert">{t("cookies.readFailed", { reason: reason(chrome.error) })}</p>
      </section>
    );
  if (!chrome.data) return null;
  // Only the Mac app imports: without it nothing can take the cookies, so say so before any pick.
  const desktop = chrome.data.desktop !== false;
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
  const start = () => {
    // Each opening looks anew: the person may have changed macOS's setting since the last one.
    client.removeQueries({ queryKey: keys.ui.browserCookies.profiles });
    client.removeQueries({ queryKey: keys.ui.browserCookies.previews });
    setOpen(true);
  };
  return (
    <section aria-label={t("cookies.title")} className="flex flex-col items-start gap-2 text-sm">
      <h3 className="font-medium">{t("cookies.title")}</h3>
      {chrome.data.supported ? (
        <>
          <p className="text-muted-foreground">
            {sites.length === 1
              ? t("cookies.one")
              : sites.length
                ? t("cookies.some", { count: sites.length })
                : t("cookies.none")}
          </p>
          <Button type="button" variant="outline" disabled={!desktop} onClick={start}>
            {t("cookies.import")}
          </Button>
          {!desktop && <p className="text-muted-foreground">{t("cookies.needsDesktop")}</p>}
          {sites.length > 0 && <p className="text-muted-foreground">{t("cookies.python")}</p>}
        </>
      ) : (
        <>
          <p>{t("cookies.unavailable")}</p>
          {chrome.data.reason && <p className="text-muted-foreground">{chrome.data.reason}</p>}
        </>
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

function ImportDialog({ onClose }: { onClose: (done?: string) => void }) {
  const titleId = useId();
  const profileId = useId();
  const filterId = useId();
  const [picked, setPicked] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const [running, setRunning] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const grant = useRef<string | null>(null);
  const listed = useQuery({
    ...ONCE,
    queryKey: keys.ui.browserCookies.profiles,
    queryFn: async () => {
      const { grant: given, ...found } = await unwrap(
        api.POST("/ui/browser/cookie/profiles", { body: { grant: grant.current } }),
      );
      grant.current = given ?? null;
      return found;
    },
  });
  const profiles = listed.data?.profiles ?? [];
  const profile = picked ?? profiles[0]?.id ?? "";
  const preview = useQuery({
    ...ONCE,
    queryKey: keys.ui.browserCookies.preview(profile),
    queryFn: async () => {
      const { grant: given, ...found } = await unwrap(
        api.POST("/ui/browser/cookie/preview", { body: { profile, grant: grant.current } }),
      );
      grant.current = given ?? null;
      return found;
    },
    enabled: profile !== "",
  });
  const reading = listed.isFetching || preview.isFetching;
  // Why there is no list, in hz's words: they name the setting or what to open.
  const missing = reading
    ? null
    : listed.isError
      ? reason(listed.error)
      : (listed.data?.reason ?? (preview.isError ? reason(preview.error) : null));
  const [again, setAgain] = useState(false);
  const retry = () => {
    if (reading) return;
    setAgain(true);
    void (profile ? preview : listed).refetch();
  };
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
        api.POST("/ui/browser/cookie/import", {
          body: { profile, site: [...chosen].sort(compareCodeUnits), grant: grant.current },
        }),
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
                  setPicked(event.target.value);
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
          {listed.data?.supported !== false && <p>{t("cookies.access")}</p>}
          {missing === null && (
            <>
              <p className="text-muted-foreground">{t("cookies.note")}</p>
              <p className="text-muted-foreground">{t("cookies.python")}</p>
            </>
          )}
          {reading && <output>{t("cookies.loading")}</output>}
          {missing !== null && (
            <div role="alert">
              {listed.data?.supported === false && <p>{t("cookies.unavailable")}</p>}
              <p>{missing}</p>
            </div>
          )}
          {!reading && missing === null && listed.data && !profile && <p>{t("cookies.noProfiles")}</p>}
          {!reading && preview.data && all.length === 0 && <p>{t("cookies.empty")}</p>}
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
            {missing !== null || (again && reading) ? (
              <PaneAction primary icon={RefreshCw} spinning={reading} onClick={retry}>
                {t("cookies.again")}
              </PaneAction>
            ) : (
              <PaneAction primary icon={Download} onClick={() => void run()} disabled={!chosen.size || running}>
                {t("cookies.run")}
              </PaneAction>
            )}
            <PaneAction icon={X} onClick={() => onClose()} disabled={running}>
              {t("cookies.cancel")}
            </PaneAction>
          </PaneActions>
        </div>
      </div>
    </div>
  );
}
