// The API key a plugin's AI takes, with the most it may cost: one place, one press (ADR 0202).
import { useQueryClient } from "@tanstack/react-query";
import { Settings2, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { SchemaAccessOption } from "@/api/client";
import { keys } from "@/api/keys";
import { useConfig, useRemoveAiKey, useSetAiKey, useSetSetting } from "@/api/queries";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { dollars, limitsIn } from "./aiLimits";
import { KeyOnMyMacs, SharedKeyOffer, TakeBack, useSharedKey, useSharedKeyAct, useSharedKeyBusy } from "./KeyOnMyMacs";
import { actOnSharedKey, pressSharedKey, SharedKeyError } from "./sharedKey";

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

/** Typed here, kept by the plugin in the credentials store, never shown again; the limits are saved with it. */
export function PluginKey({ option }: { option: SchemaAccessOption }) {
  const [secret, setSecret] = useState("");
  const [typed, setTyped] = useState<Partial<Record<LimitKey, string>>>({});
  const [more, setMore] = useState(false);
  const [working, setWorking] = useState(false);
  const [stopped, setStopped] = useState("");
  const client = useQueryClient();
  const store = useSetAiKey(option.name);
  const remove = useRemoveAiKey(option.name);
  const save = useSetSetting();
  const config = useConfig();
  const shared = useSharedKey(option).data;
  const everywhere = useSharedKeyAct(option);
  const [shareToo, setShareToo] = useState(false);
  const [removing, setRemoving] = useState(false);
  const known = option.limits ? limitsIn(config.data?.settings) : null;
  const sharingNow = useSharedKeyBusy(option);
  const busy = working || remove.isPending || sharingNow;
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
  const error = save.error ?? store.error ?? remove.error ?? everywhere.error ?? config.error;
  // A new key goes where the one before it went, unless its switch says otherwise.
  const sharing = secret.trim() !== "" && (shareToo || shared?.offer?.used === true);
  const elsewhere =
    shared?.offer != null || shared?.copies.some((copy) => !copy.here && ["uses", "older"].includes(copy.state));
  // A key whose limits can't be shown is not taken.
  const shown = known !== null || !option.limits;
  const ready = !busy && shown && !wrong && (secret.trim() !== "" || changed.length > 0);
  const submit = async () => {
    if (!ready) return;
    fresh();
    setWorking(true);
    try {
      // The app counts the press only now, before anything is awaited.
      const press = sharing ? await pressSharedKey("share", option.name) : null;
      await keep(press);
    } catch (problem) {
      // What hz refused, its own request says below.
      if (problem instanceof SharedKeyError) setStopped(problem.message);
    } finally {
      setWorking(false);
    }
  };
  /** What went wrong at an earlier press says nothing about this one. */
  const fresh = () => {
    for (const earlier of [save, store, remove, everywhere]) earlier.reset();
    setStopped("");
  };
  /** Saves the limits typed here and says whether the ones in force are now those the form shows. */
  const keepLimits = async () => {
    // One that looks unchanged was typed too, and somebody may have raised it elsewhere since this page read it.
    if (!known) return true;
    for (const { key } of LIMITS)
      if (typed[key] !== undefined) await save.mutateAsync({ key: `heinzel.${key}`, value: String(usd(key)) });
    const held = limitsIn((await config.refetch({ throwOnError: true })).data?.settings)?.limits;
    setTyped({});
    if (LIMITS.every(({ key }) => held?.[key] === amount(key))) return true;
    setStopped(secret.trim() ? t("aiAccess.setup.otherLimitsNoKey") : t("aiAccess.setup.otherLimits"));
    return false;
  };
  const keep = async (press: string | null) => {
    // The limits first: no answer is billed before they hold.
    if (!(await keepLimits()) || !secret.trim()) return;
    const key = secret.trim();
    await store.mutateAsync(key);
    setSecret(""); // gone from the page as soon as it is kept
    if (press === null) return;
    try {
      await actOnSharedKey("share", option.name, press, key);
      setShareToo(false); // from here on the switch shows what is so
    } catch (problem) {
      setStopped(t("sharedKey.keptHereOnly", { why: problem instanceof Error ? problem.message : String(problem) }));
    }
    await client.invalidateQueries({ queryKey: keys.ai.access.shared(option.name) });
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
          setStopped("");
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
        void submit(); // what goes wrong is said below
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
        <SharedKeyOffer
          option={option}
          limits={known.limits}
          keepLimits={() => {
            fresh();
            return keepLimits();
          }}
          disabled={busy || wrong !== undefined || secret.trim() !== ""}
        />
      )}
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
          {LIMITS.some(({ key }) => known.fixed(key)) && (
            <p className="text-ui-sm text-muted-foreground">{t("aiAccess.setup.fixedLimit")}</p>
          )}
          <p className="text-ui-sm text-muted-foreground">{t("aiAccess.setup.monthCounted")}</p>
          <KeyOnMyMacs
            option={option}
            typing={secret.trim() !== ""}
            wanted={shareToo}
            onWanted={setShareToo}
            allMonth={amount("all_month_max_usd")}
            busy={busy}
          />
        </fieldset>
      )}
      {(error || stopped) && (
        <p role="alert" className="text-sm text-bad">
          {error?.message ?? stopped}
        </p>
      )}
      {removing && kept && elsewhere && (
        <TakeBack
          text={t("sharedKey.removeText", { who: option.goes_to || t("sharedKey.issuer") })}
          busy={busy}
          choices={[
            { act: "here", label: t("sharedKey.here"), icon: Trash2 },
            { act: "everywhere", label: t("sharedKey.everywhere"), icon: Trash2 },
          ]}
          onChoose={(act) => {
            const done = { onSuccess: () => setRemoving(false) };
            if (act === "here") remove.mutate(undefined, done);
            else everywhere.mutate({ act }, done);
          }}
          onCancel={() => setRemoving(false)}
        />
      )}
      <PaneActions align="end" words="all">
        {kept && (
          <PaneAction
            key="remove"
            icon={Trash2}
            type="button"
            disabled={busy}
            onClick={() => (elsewhere ? setRemoving(true) : remove.mutate())}
          >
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
