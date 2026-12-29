// How hard one Heinzel thinks (ADR 0158): the AI provider, then Auto / Low / Medium / High, saved at once with Undo.
// The provider defines what each level runs on, so the section says in words what was resolved and never names a model
// outside the "Advanced: exact model" disclosure, which is the only place an exact model is chosen.
import { BatteryFull, BatteryLow, BatteryMedium, ChevronDown, Sparkles, Undo2 } from "lucide-react";
import { useId, useRef, useState } from "react";
import type { SchemaAccessOption, SchemaLevelView } from "@/api/client";
import { type LevelChange, useAiAccess, useHeinzelLevel, useSetHeinzelLevel } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { type Segment, SegmentedControl } from "@/components/ui/segmented";
import { useWrongAi } from "@/heinzel/wrongAi";
import { type MessageKey, t } from "@/i18n";

type Level = SchemaLevelView["level"];
type Failed = "level" | "provider" | "model" | "undo";
type Undoable = { readonly message: string; readonly restore: LevelChange };

const LEVELS: readonly Segment<Level>[] = [
  { value: "auto", label: t("intelligence.level.auto"), icon: Sparkles },
  { value: "low", label: t("intelligence.level.low"), icon: BatteryLow },
  { value: "medium", label: t("intelligence.level.medium"), icon: BatteryMedium },
  { value: "high", label: t("intelligence.level.high"), icon: BatteryFull },
];
const LEVEL_WORD: Record<Level, MessageKey> = {
  auto: "intelligence.level.auto",
  low: "intelligence.level.low",
  medium: "intelligence.level.medium",
  high: "intelligence.level.high",
};
const MEANS: Record<Level, MessageKey> = {
  auto: "intelligence.means.auto",
  low: "intelligence.means.low",
  medium: "intelligence.means.medium",
  high: "intelligence.means.high",
};
const ERROR: Record<Failed, MessageKey> = {
  level: "intelligence.error.level",
  provider: "intelligence.error.provider",
  model: "intelligence.error.model",
  undo: "intelligence.error.undo",
};
/** Outside the advanced disclosure no model is named: a model id in a backend sentence becomes "(see Advanced)". */
export function withoutModels(text: string, models: readonly string[]): string {
  return [...new Set(models)]
    .filter(Boolean)
    .sort((a, b) => b.length - a.length)
    .reduce((out, model) => out.split(model).join(t("intelligence.theExactModel")), text);
}
const ROW = "flex min-h-11 items-center gap-2 rounded-md px-2 text-ui";

/** The resolved choice in words, e.g. "Your provider has no Low model, so Medium is used." Never a model name. */
export function sourceSentence(view: SchemaLevelView): string | null {
  const ran = view.runs_as?.level;
  if (!ran) return null;
  const word = (level: Level | "low" | "medium" | "high") => t(LEVEL_WORD[level]).toLowerCase();
  // Auto asks for Medium by one fixed rule, so "nearest" is measured from Medium.
  const asked = ran.asked === "auto" ? "medium" : ran.asked;
  const base = {
    exact: t("intelligence.source.exact"),
    declared: t("intelligence.source.declared", { ran: word(ran.ran) }),
    nearest: t("intelligence.source.nearest", { asked: word(asked), ran: word(ran.ran) }),
    "provider-default": t("intelligence.source.providerDefault"),
  }[ran.source];
  return ran.asked === "auto" && ran.source !== "exact" && ran.source !== "provider-default"
    ? `${t("intelligence.source.auto", { ran: word(asked) })} ${base}`
    : base;
}

/** hz's test model: offered only where it is chosen already. */
const TEST_MODEL = "dummy";
/** "Claude", whichever of its ways is used; another AI by its own name. */
const personsName = (option: SchemaAccessOption) =>
  option.name === "claude-code" ? "Claude" : option.title.replace(/ plan$/, "");

/** The AI this Heinzel thinks with, as a person calls it; null while hz has not said or none is chosen. */
export function aiOf(
  view: SchemaLevelView | undefined,
  access: { options?: SchemaAccessOption[]; selected?: string | null } | undefined,
): { access: string; name: string } | null {
  const used = access?.options?.find((option) => option.name === (view?.provider ?? access.selected));
  return view && used ? { access: used.name, name: personsName(used) } : null;
}

export function IntelligenceSection({ sessionId }: { readonly sessionId: string }) {
  const level = useHeinzelLevel(sessionId);
  const access = useAiAccess();
  const wrong = useWrongAi(sessionId);
  const save = useSetHeinzelLevel(sessionId);
  const [failed, setFailed] = useState<{ kind: Failed; reason: string } | null>(null);
  const [undo, setUndo] = useState<Undoable | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [advanced, setAdvanced] = useState(false);
  const advancedId = useId();
  const levelBox = useRef<HTMLDivElement>(null);
  const providerLegend = useId();
  const view = level.data;
  if (level.isPending) return <p className="text-ui text-muted-foreground">{t("intelligence.loading")}</p>;
  if (!view)
    return (
      <p role="alert" className="text-ui text-bad">
        {t("intelligence.loadFailed", { reason: level.error?.message ?? "" })}
      </p>
    );

  const options = access.data?.options ?? [];
  const selected = access.data?.selected ?? null;
  const configured = options.find((option) => option.name === selected);
  const providerName = view.provider ?? selected;
  const offer = options.find((option) => option.name === providerName);
  // Only what Heinzels can work through. The configured AI access is the first row ("as set in Settings"), so it is not
  // listed a second time unless pinned.
  const providers = options.filter(
    (option) =>
      option.name === view.provider ||
      (option.name !== selected &&
        option.name !== TEST_MODEL &&
        option.heinzels !== false &&
        option.status !== "needs setup"),
  );
  const pending = save.isPending;
  const known = [view.model ?? "", ...options.flatMap((option) => option.models ?? [])];
  const quiet = (text: string) => withoutModels(text, known);
  const focusLevel = () => levelBox.current?.querySelector<HTMLElement>('[role="radio"][aria-checked="true"]')?.focus();

  const change = (kind: Failed, change: LevelChange, restore: LevelChange | null, message: string) => {
    setFailed(null);
    setDone(null);
    save.mutate(
      { ...change, expectedRevision: view.profile_revision },
      {
        onSuccess: () => {
          setUndo(restore ? { message, restore } : null);
          setDone(restore ? message : t("intelligence.undone"));
        },
        onError: (error) => {
          setUndo(null);
          setFailed({ kind, reason: quiet(error.message) });
        },
        // Undo goes away when pressed: keep the keyboard in the section, on the chosen level.
        onSettled: () => {
          if (kind === "undo") focusLevel();
        },
      },
    );
  };
  // The newest press, also while an earlier one is being saved: hz gets them one after the other. So the control is
  // never busy, which would drop a press; the pressed level shows at once.
  const wanted = (pending && save.variables?.level) || view.level;
  const pickLevel = (next: Level) => {
    if (next === wanted) return;
    change("level", { level: next }, { level: wanted }, t("intelligence.saved.level", { level: t(LEVEL_WORD[next]) }));
  };
  const pickProvider = (next: string) => {
    if ((view.provider ?? "") === next || pending) return;
    // An exact model belongs to its provider, so it goes when the provider does.
    change(
      "provider",
      { provider: next, model: "" },
      { provider: view.provider ?? "", model: view.model ?? "" },
      t("intelligence.saved.provider"),
    );
  };
  const pickModel = (next: string) => {
    if ((view.model ?? "") === next || pending) return;
    change("model", { model: next }, { model: view.model ?? "" }, t("intelligence.saved.model"));
  };
  const undoLast = () => {
    if (!undo) return;
    const restore = undo.restore;
    change("undo", restore, null, t("intelligence.undone"));
  };

  const sentence = sourceSentence(view);
  return (
    <section aria-labelledby={`${providerLegend}-title`} className="space-y-4">
      <h3 id={`${providerLegend}-title`} className="sr-only">
        {t("intelligence.title")}
      </h3>
      <fieldset className="space-y-1" aria-busy={pending || undefined}>
        <legend id={providerLegend} className="text-xs text-muted-foreground">
          {t("intelligence.provider")}
        </legend>
        <ProviderRow
          name=""
          label={
            configured
              ? t("intelligence.providerConfigured", { title: personsName(configured) })
              : t("intelligence.providerConfiguredNone")
          }
          goesTo={configured?.goes_to}
          checked={!view.provider}
          disabled={pending}
          onPick={pickProvider}
        />
        {providers.map((option) => (
          <ProviderRow
            key={option.name}
            name={option.name}
            label={personsName(option)}
            goesTo={option.goes_to}
            checked={view.provider === option.name}
            disabled={pending}
            onPick={pickProvider}
          />
        ))}
      </fieldset>
      <div ref={levelBox} className="space-y-1">
        <SegmentedControl
          legend={t("intelligence.level")}
          segments={LEVELS}
          value={wanted}
          onSelect={pickLevel}
          selectOnArrow
        />
        <p className="text-ui text-muted-foreground">{t(MEANS[view.level])}</p>
        {sentence && <p className="text-ui">{sentence}</p>}
        {/* What keeps it from every answer stands at the top of its page, once. */}
        {view.problem && !wrong && (
          <p className="text-ui text-warn">{t("intelligence.problem", { problem: quiet(view.problem) })}</p>
        )}
      </div>
      <div aria-live="polite" className="flex flex-wrap items-center gap-2 empty:hidden">
        {done && !failed && <span className="text-ui">{done}</span>}
        {undo && !failed && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="min-h-11"
            aria-disabled={pending || undefined}
            onClick={undoLast}
          >
            <Undo2 aria-hidden className="size-4" />
            {t("intelligence.undo")}
          </Button>
        )}
      </div>
      {failed && (
        <p role="alert" className="text-ui text-bad">
          {t(ERROR[failed.kind], { reason: failed.reason })}
        </p>
      )}
      <div className="space-y-2">
        <Button
          type="button"
          variant="ghost"
          aria-expanded={advanced}
          aria-controls={advancedId}
          onClick={() => setAdvanced(!advanced)}
          className="min-h-11 px-0 text-ui font-normal text-muted-foreground"
        >
          <ChevronDown aria-hidden className={`size-4 ${advanced ? "" : "-rotate-90"}`} />
          {t("intelligence.advanced")}
        </Button>
        {advanced && (
          <div id={advancedId}>
            <Offers offer={offer} model={view.model} disabled={pending} onPick={pickModel} />
          </div>
        )}
      </div>
    </section>
  );
}

function ProviderRow(props: {
  readonly name: string;
  readonly label: string;
  /** The company that reads along, said before the press. */
  readonly goesTo?: string | undefined;
  readonly checked: boolean;
  readonly disabled: boolean;
  readonly onPick: (name: string) => void;
}) {
  const goesTo = useId();
  return (
    <div>
      <label className={ROW}>
        <input
          type="radio"
          name="intelligence-provider"
          className="size-4"
          aria-describedby={props.goesTo ? goesTo : undefined}
          checked={props.checked}
          aria-disabled={props.disabled || undefined}
          onChange={() => props.onPick(props.name)}
        />
        {props.label}
      </label>
      {props.goesTo && (
        <p id={goesTo} className="-mt-2 pb-2 pl-8 text-xs text-muted-foreground [overflow-wrap:anywhere]">
          {t("intelligence.goesTo", { who: props.goesTo })}
        </p>
      )}
    </div>
  );
}

/** The provider's offers. One that didn't answer is shown unavailable and can't be picked. */
function Offers(props: {
  readonly offer: SchemaAccessOption | undefined;
  readonly model: string | null;
  readonly disabled: boolean;
  readonly onPick: (name: string) => void;
}) {
  const models = props.offer?.models ?? [];
  if (models.length === 0) return <p className="text-ui text-muted-foreground">{t("intelligence.modelsEmpty")}</p>;
  const silent = new Set(props.offer?.unavailable_models ?? []);
  const titles = props.offer?.model_titles ?? {};
  return (
    <fieldset className="space-y-1">
      <legend className="text-xs text-muted-foreground">{t("intelligence.models")}</legend>
      <p className="text-xs text-muted-foreground">{t("intelligence.advancedNote")}</p>
      <label className={ROW}>
        <input
          type="radio"
          name="intelligence-model"
          className="size-4"
          checked={!props.model}
          aria-disabled={props.disabled || undefined}
          onChange={() => props.onPick("")}
        />
        {t("intelligence.modelNone")}
      </label>
      {props.model && !models.includes(props.model) && (
        <label className={ROW}>
          <input type="radio" name="intelligence-model" className="size-4" checked readOnly />
          {t("intelligence.modelStale", { name: props.model })}
        </label>
      )}
      {models.map((name) => {
        const gone = silent.has(name);
        return (
          <label key={name} className={ROW}>
            <input
              type="radio"
              name="intelligence-model"
              className="size-4"
              checked={props.model === name}
              disabled={gone && props.model !== name}
              aria-disabled={props.disabled || undefined}
              onChange={() => {
                if (!gone) props.onPick(name);
              }}
            />
            {gone ? t("intelligence.modelUnavailable", { name: titles[name] ?? name }) : (titles[name] ?? name)}
          </label>
        );
      })}
    </fieldset>
  );
}
