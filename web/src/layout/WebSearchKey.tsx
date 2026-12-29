// The key of the search service, such as Brave Search, on its page in Settings (ADR 0226): typed here, kept in the
// keychain by its plugin, never shown again. Above it who searches now, below it how much of the month is left.
import { ExternalLink, KeyRound, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useWebSearchKey, useWebSearchStanding } from "@/api/queries";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";

export function WebSearchKey() {
  const [secret, setSecret] = useState("");
  const standing = useWebSearchStanding();
  const save = useWebSearchKey();
  const field = useRef<HTMLInputElement>(null);
  const missing = standing.data?.key === "missing";
  // The one thing to do on this page, wherever one came from.
  useEffect(() => {
    if (missing) field.current?.focus();
  }, [missing]);
  if (standing.isError) return <p role="alert">{t("webSearch.unavailable")}</p>;
  const now = standing.data;
  if (!now?.service) return null;
  const kept = now.key === "kept";
  const ready = !save.isPending && secret.trim() !== "";
  return (
    <section className="mb-4 space-y-2 rounded-xl border border-border bg-card p-3 text-sm">
      <h3 className="font-medium">{t("webSearch.title")}</h3>
      <p data-web-search="">{now.says}</p>
      {now.key !== "not-needed" && (
        <form
          className="flex flex-col gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            // Gone from the page as soon as it is kept; what goes wrong is said below.
            if (ready) save.mutate(secret.trim(), { onSuccess: () => setSecret("") });
          }}
        >
          <label className="flex flex-col gap-1 text-sm">
            {t("webSearch.key", { service: now.service })}
            <input
              ref={field}
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={secret}
              disabled={save.isPending}
              placeholder={kept ? t("webSearch.keyStored") : ""}
              onChange={(event) => {
                save.reset();
                setSecret(event.target.value);
              }}
              className="rounded-md border border-border bg-background px-2 py-1 font-mono text-ui-sm"
            />
          </label>
          <p className="text-ui-sm text-muted-foreground">{t(kept ? "webSearch.keyKept" : "webSearch.keyNote")}</p>
          {save.isError && (
            <p role="alert" className="text-sm text-bad">
              {save.error.message}
            </p>
          )}
          <PaneActions align="end" words="all">
            {!kept && now.key_page && (
              <PaneAction key="page" icon={ExternalLink} href={now.key_page}>
                {t("webSearch.keyPage")}
              </PaneAction>
            )}
            {kept && (
              <PaneAction
                key="remove"
                icon={Trash2}
                type="button"
                disabled={save.isPending}
                onClick={() => save.mutate(null)}
              >
                {t("webSearch.removeKey")}
              </PaneAction>
            )}
            <PaneAction key="save" icon={KeyRound} primary type="submit" disabled={!ready}>
              {t("webSearch.saveKey")}
            </PaneAction>
          </PaneActions>
        </form>
      )}
      {kept && (
        <p className="text-ui-sm text-muted-foreground">
          {t("webSearch.month", { left: now.left, most: now.month_max, cents: (now.usd_each * 100).toString() })}
        </p>
      )}
    </section>
  );
}
