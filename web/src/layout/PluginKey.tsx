// The API key a plugin's AI takes, with the most it may cost: one place, one press (ADR 0202).
import { Settings2, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { SchemaAccessOption } from "@/api/client";
import { useConfig, useRemoveAiKey, useSetAiKey, useSetSetting } from "@/api/queries";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";

/** The limits in dollars. None may be higher than the one it lies `within`; the last two are folded away. */
const LIMITS = [
  { key: "all_month_max_usd", label: "aiAccess.setup.monthAll", within: null, tooHigh: null },
  {
    key: "session_max_usd",
    label: "aiAccess.setup.monthEach",
    within: "all_month_max_usd",
    tooHigh: "aiAccess.setup.eachTooHigh",
  },
  {
    key: "message_max_usd",
    label: "aiAccess.setup.answer",
    within: "session_max_usd",
    tooHigh: "aiAccess.setup.answerTooHigh",
  },
  {
    key: "jobs_day_max_usd",
    label: "aiAccess.setup.jobsDay",
    within: "session_max_usd",
    tooHigh: "aiAccess.setup.jobsTooHigh",
  },
] as const;
type Limit = (typeof LIMITS)[number];
type LimitKey = Limit["key"];
const FIRST = LIMITS.slice(0, 2);
const FOLDED = LIMITS.slice(2);

/** The limits as they are now, and which are set in the environment and can't be changed from here. */
function useLimits() {
  const settings = useConfig().data?.settings.filter((setting) => setting.section === "heinzel") ?? [];
  const found = (key: LimitKey) => settings.find((setting) => setting.key === key);
  const usd = (key: LimitKey) => Number(found(key)?.value ?? found(key)?.default ?? Number.NaN);
  const limits = {
    all_month_max_usd: usd("all_month_max_usd"),
    session_max_usd: usd("session_max_usd"),
    message_max_usd: usd("message_max_usd"),
    jobs_day_max_usd: usd("jobs_day_max_usd"),
  };
  if (Object.values(limits).some(Number.isNaN)) return null;
  return { limits, fixed: (key: LimitKey) => found(key)?.source === "env" };
}

const dollars = (usd: number) => `$${Number.isInteger(usd) ? usd : usd.toFixed(2)}`;

/** Typed here, kept by the plugin in the credentials store, never shown again; the limits are saved with it. */
export function PluginKey({ option }: { option: SchemaAccessOption }) {
  const [secret, setSecret] = useState("");
  const [typed, setTyped] = useState<Partial<Record<LimitKey, string>>>({});
  const [more, setMore] = useState(false);
  const store = useSetAiKey(option.name);
  const remove = useRemoveAiKey(option.name);
  const save = useSetSetting();
  const now = useLimits();
  const known = option.limits ? now : null;
  const busy = store.isPending || remove.isPending || save.isPending;
  const kept = option.key === "kept";
  const secretField = useRef<HTMLInputElement>(null);
  // A missing key is what the set-up is open for.
  useEffect(() => {
    if (!kept) secretField.current?.focus();
  }, [kept]);
  const usd = (key: LimitKey) => Number((typed[key] ?? "").trim().replace(",", "."));
  const amount = (key: LimitKey) => (typed[key] === undefined ? (known?.limits[key] ?? Number.NaN) : usd(key));
  /** What is wrong with a limit, in words; one from before that nobody touches here is left alone. */
  const wrongWith = ({ key, within, tooHigh }: Limit) => {
    if (typed[key] !== undefined && !(Number.isFinite(usd(key)) && usd(key) > 0)) return t("aiAccess.setup.monthWrong");
    if (!within || known?.fixed(key) || (typed[key] === undefined && typed[within] === undefined)) return null;
    return amount(key) > amount(within) ? t(tooHigh) : null;
  };
  const wrong = LIMITS.map(wrongWith).find((words) => words !== null);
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
  const field = (limit: Limit) => (
    <label key={limit.key} className="flex flex-col gap-1 text-sm">
      {t(limit.label)}
      <input
        inputMode="decimal"
        autoComplete="off"
        value={typed[limit.key] ?? String(known?.limits[limit.key])}
        disabled={busy || known?.fixed(limit.key)}
        aria-invalid={wrongWith(limit) !== null}
        onChange={(event) => {
          save.reset();
          setTyped({ ...typed, [limit.key]: event.target.value });
        }}
        className="w-28 rounded-md border border-border bg-background px-2 py-1 text-ui-sm"
      />
    </label>
  );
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
          ref={secretField}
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
          <div className="flex flex-wrap gap-x-6 gap-y-2">{FIRST.map(field)}</div>
          <p data-limits="" className={wrong ? "text-ui-sm text-bad" : "text-ui-sm text-muted-foreground"}>
            {wrong ?? t("aiAccess.setup.monthNote")}
          </p>
          <details
            data-more-limits=""
            open={more || FOLDED.some((limit) => wrongWith(limit) !== null)}
            onToggle={(event) => setMore(event.currentTarget.open)}
            className="text-ui-sm text-muted-foreground"
          >
            <summary className="cursor-pointer select-none">
              {t("aiAccess.setup.moreLimits", {
                answer: dollars(known.limits.message_max_usd),
                day: dollars(known.limits.jobs_day_max_usd),
              })}
            </summary>
            <div className="mt-2 flex flex-wrap gap-x-6 gap-y-2 text-foreground">{FOLDED.map(field)}</div>
            <p className="mt-2">{t("aiAccess.setup.moreNote")}</p>
          </details>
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
