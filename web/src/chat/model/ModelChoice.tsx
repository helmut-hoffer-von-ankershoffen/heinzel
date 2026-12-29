// The models of the family with one plain sentence each, and below them how hard the chosen one thinks. The same choice
// stands above the message field and in the side panel; it holds for this chat, from its next answer on.
import { Check } from "lucide-react";
import { type KeyboardEvent, useId, useRef } from "react";
import type { Pays } from "@/chat/inside/money";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { EFFORT_SIGN } from "./effort";
import type { ChatModel, EffortId, ModelChange, ModelOffer } from "./useChatModel";

/** The rows and the efforts alone, for a chat and for a job. */
export function ModelRows({
  models,
  model,
  thinks,
  labelledBy,
  means,
  onPick,
}: Readonly<{
  models: readonly ModelOffer[];
  model: string | undefined;
  thinks: EffortId | null;
  labelledBy: string;
  /** What effort means, in one sentence. */
  means: string;
  onPick: (what: ModelChange) => void;
}>) {
  const effort = useId();
  const rows = useRef<(HTMLButtonElement | null)[]>([]);
  const shown = models.find((one) => one.model === model);
  const first = Math.max(
    0,
    models.findIndex((one) => one.model === model),
  );
  const move = (event: KeyboardEvent, index: number) => {
    const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    rows.current[(index + step + models.length) % models.length]?.focus();
  };
  return (
    <>
      <div role="radiogroup" aria-labelledby={labelledBy} className="-mx-2 flex flex-col">
        {models.map((one, index) => (
          <Button
            key={one.model}
            ref={(element) => {
              rows.current[index] = element;
            }}
            type="button"
            variant="ghost"
            role="radio"
            data-pane-action
            aria-checked={one.model === model}
            aria-disabled={one.usable ? undefined : true}
            tabIndex={index === first ? 0 : -1}
            onKeyDown={(event) => move(event, index)}
            onClick={() => {
              if (one.usable && one.model !== model) onPick({ model: one.model });
            }}
            className={cn(
              "h-auto min-h-11 w-full justify-start gap-3 px-2 py-1.5 text-left font-normal whitespace-normal",
              !one.usable && "cursor-default text-muted-foreground hover:bg-transparent",
            )}
          >
            <span className="min-w-0 flex-1">
              <span className="block font-medium">{one.title}</span>
              <span className="block text-xs text-muted-foreground">{one.usable ? one.line : one.why_not}</span>
            </span>
            <Check aria-hidden className={cn("size-5", one.model !== model && "invisible")} />
          </Button>
        ))}
      </div>
      {shown && shown.efforts.length > 1 && (
        <div className="flex flex-col gap-1.5">
          <h4 id={effort} className="text-sm font-medium">
            {t("model.effort")}
          </h4>
          <SegmentedControl
            legend={t("model.effort")}
            labelledBy={effort}
            byWords
            segments={shown.efforts.map((one) => ({
              value: one.effort,
              label: one.title,
              icon: EFFORT_SIGN[one.effort],
            }))}
            value={thinks}
            onSelect={(value) => {
              if (value !== thinks) onPick({ effort: value });
            }}
          />
          <p className="text-xs text-muted-foreground">{means}</p>
        </div>
      )}
    </>
  );
}

type Props = { of: ChatModel; labelledBy: string; pays: Pays };

export function ModelChoice({ of, labelledBy, pays }: Readonly<Props>) {
  const { view, change } = of;
  if (!view) return null;
  const { models, next, usual, chosen } = view;
  // A press is seen at once; what hz answers takes its place.
  const asked = change.isPending ? change.variables : null;
  return (
    <>
      <ModelRows
        models={models}
        model={asked?.model === "" ? usual?.model : (asked?.model ?? next?.model)}
        thinks={asked?.effort ?? (asked?.model ? null : next?.effort) ?? null}
        labelledBy={labelledBy}
        means={t(pays === "use" ? "model.effort.meansCost" : "model.effort.means")}
        onPick={of.choose}
      />
      {of.during && (
        <p role="status" className="text-sm">
          {t("model.during")}
        </p>
      )}
      {change.isError && (
        <p role="alert" className="text-sm">
          {change.error.message}
        </p>
      )}
      {view.problem && <p className="text-sm text-warn">{view.problem}</p>}
      {chosen && usual && (
        <div className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
          <p className="min-w-0 flex-1">{t("model.onlyHere", { model: usual.title })}</p>
          <Button type="button" variant="ghost" data-pane-action size="sm" onClick={() => of.choose({ model: "" })}>
            {t("model.usual")}
          </Button>
        </div>
      )}
    </>
  );
}
