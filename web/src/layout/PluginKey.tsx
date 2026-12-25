// The API key a plugin's AI takes, with the most it may cost: one place, one press (ADR 0202).
import { Settings2, Trash2 } from "lucide-react";
import { useState } from "react";
import type { SchemaAccessOption } from "@/api/client";
import { useConfig, useRemoveAiKey, useSetAiKey, useSetSetting } from "@/api/queries";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";

/** The two limits of a month, the one for all Heinzels first. */
const LIMITS = [
  { key: "all_month_max_usd", label: "aiAccess.setup.monthAll" },
  { key: "session_max_usd", label: "aiAccess.setup.monthEach" },
] as const;
type LimitKey = (typeof LIMITS)[number]["key"];

/** The limits in dollars as they are now, and which are set in the environment and can't be changed from here. */
function useLimits() {
  const settings = useConfig().data?.settings.filter((setting) => setting.section === "heinzel") ?? [];
  const found = (key: string) => settings.find((setting) => setting.key === key);
  const usd = (key: string) => Number(found(key)?.value ?? found(key)?.default ?? Number.NaN);
  const limits = { all_month_max_usd: usd("all_month_max_usd"), session_max_usd: usd("session_max_usd") };
  const answer = usd("message_max_usd");
  if ([answer, ...Object.values(limits)].some(Number.isNaN)) return null;
  return { limits, answer, fixed: (key: LimitKey) => found(key)?.source === "env" };
}

/** Typed here, kept by the plugin in the credentials store, never shown again; the limits are saved with it. */
export function PluginKey({ option }: { option: SchemaAccessOption }) {
  const [secret, setSecret] = useState("");
  const [typed, setTyped] = useState<Partial<Record<LimitKey, string>>>({});
  const store = useSetAiKey(option.name);
  const remove = useRemoveAiKey(option.name);
  const save = useSetSetting();
  const now = useLimits();
  const known = option.limits ? now : null;
  const busy = store.isPending || remove.isPending || save.isPending;
  const kept = option.key === "kept";
  const usd = (key: LimitKey) => Number((typed[key] ?? "").trim().replace(",", "."));
  const wrong = LIMITS.some(({ key }) => typed[key] !== undefined && !(Number.isFinite(usd(key)) && usd(key) > 0));
  const changed = LIMITS.filter(({ key }) => known && typed[key] !== undefined && usd(key) !== known.limits[key]);
  const error = save.error ?? store.error ?? remove.error;
  const ready = !busy && !wrong && (secret.trim() !== "" || changed.length > 0);
  const submit = async () => {
    if (!ready) return;
    remove.reset();
    // The limits first: no answer is billed before they hold.
    for (const { key } of changed) await save.mutateAsync({ key: `heinzel.${key}`, value: String(usd(key)) });
    setTyped({});
    if (!secret.trim()) return;
    await store.mutateAsync(secret.trim());
    setSecret(""); // gone from the page as soon as it is kept
  };
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        void submit().catch(() => undefined); // said below
      }}
    >
      <label className="flex flex-col gap-1 text-sm">
        {t("aiAccess.setup.key")}
        <input
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={secret}
          disabled={busy}
          placeholder={kept ? t("aiAccess.setup.keyStored") : ""}
          onChange={(event) => {
            store.reset();
            setSecret(event.target.value);
          }}
          className="rounded-md border border-border bg-background px-2 py-1 font-mono text-ui-sm"
        />
      </label>
      <p data-key-state="" className="text-ui-sm text-muted-foreground">
        {kept ? t("aiAccess.setup.keyKept") : t("aiAccess.setup.keyNote")}
      </p>
      {known && (
        <fieldset className="flex flex-col gap-2">
          <legend className="pb-1 text-sm font-medium">{t("aiAccess.setup.limits")}</legend>
          <div className="flex flex-wrap gap-x-6 gap-y-2">
            {LIMITS.map(({ key, label }) => (
              <label key={key} className="flex flex-col gap-1 text-sm">
                {t(label)}
                <input
                  inputMode="decimal"
                  autoComplete="off"
                  value={typed[key] ?? String(known.limits[key])}
                  disabled={busy || known.fixed(key)}
                  aria-invalid={typed[key] !== undefined && !(usd(key) > 0)}
                  onChange={(event) => {
                    save.reset();
                    setTyped({ ...typed, [key]: event.target.value });
                  }}
                  className="w-28 rounded-md border border-border bg-background px-2 py-1 text-ui-sm"
                />
              </label>
            ))}
          </div>
          <p data-limits="" className={wrong ? "text-ui-sm text-bad" : "text-ui-sm text-muted-foreground"}>
            {wrong
              ? t("aiAccess.setup.monthWrong")
              : t("aiAccess.setup.monthNote", { answer: `$${known.answer.toFixed(2)}` })}
          </p>
          <p className="text-ui-sm text-muted-foreground">{t("aiAccess.setup.monthCounted")}</p>
        </fieldset>
      )}
      {error && (
        <p role="alert" className="text-sm text-bad">
          {error.message}
        </p>
      )}
      <PaneActions align="end" words="all">
        {kept && (
          <PaneAction key="remove" icon={Trash2} type="button" disabled={busy} onClick={() => remove.mutate()}>
            {t("aiAccess.setup.removeKey")}
          </PaneAction>
        )}
        <PaneAction key="save" icon={Settings2} primary type="submit" disabled={!ready}>
          {changed.length > 0 && !secret.trim() ? t("aiAccess.setup.save") : t("aiAccess.setup.saveKey")}
        </PaneAction>
      </PaneActions>
    </form>
  );
}
