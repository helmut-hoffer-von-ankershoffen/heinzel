// "Its AI": the ways to answer, in words, with what an answer like the last ones costs on each; a press changes it for
// the next message. Which model that is stands beside it; another provider or an exact model is chosen on its page.
import { Gauge, Scale } from "lucide-react";
import { useContext } from "react";
import { useHeinzelLevel, useSetHeinzelLevel } from "@/api/queries";
import type { SchemaChatInside, SchemaSessionSnapshot } from "@/api/schema";
import { ModelChoice } from "@/chat/model/ModelChoice";
import type { ChatModel } from "@/chat/model/useChatModel";
import { SegmentedControl } from "@/components/ui/segmented";
import { t } from "@/i18n";
import { BlockHeading, NotYet } from "./Block";
import { cents, dollars, type Pays } from "./money";

type Price = SchemaChatInside["levels"][number];
type Way = "quick" | "good";

/** A level that isn't offered in the chat was chosen on its page, as an exact model is. */
const WAY: Record<Price["level"], Way | null> = { low: "quick", auto: "good", medium: "good", high: null };
const ICON = { quick: Gauge, good: Scale } as const;

export function Ai({
  sessionId,
  name,
  levels,
  costs,
  pays,
  model,
}: Readonly<{
  sessionId: string;
  name: string;
  levels: readonly Price[];
  costs: SchemaSessionSnapshot["costs"] | undefined;
  /** No amount stands anywhere unless each answer is paid by use. */
  pays: Pays;
  model: ChatModel;
}>) {
  const heading = useContext(BlockHeading);
  const level = useHeinzelLevel(sessionId);
  const save = useSetHeinzelLevel(sessionId);
  const view = level.data;
  const most = costs && pays === "use" && (
    <p className="text-xs text-muted-foreground">
      {t("inside.ai.most", { most: dollars(costs.message_max_usd) })}{" "}
      {t("inside.ai.month", { spent: cents(costs.spent_usd ?? 0), most: dollars(costs.session_max_usd), name })}
    </p>
  );
  // The same choice as beside Send, wherever this hz has it.
  if (model.offers)
    return (
      <>
        <ModelChoice of={model} labelledBy={heading} pays={pays} />
        {most}
      </>
    );
  if (!view) return <NotYet read={level} failed={t("inside.failed")} />;
  const wayOf = (price: Price) => WAY[price.level];
  const ways = levels.map(wayOf).filter((one) => one !== null);
  // An exact model that none of them would bring was chosen on its page.
  const now = levels.find((price) =>
    view.model
      ? price.named && price.model === view.model && price.level === view.level
      : wayOf(price) === WAY[view.level],
  );
  const way = now && !(now.named && !view.model) ? wayOf(now) : null;
  const pick = (next: Way) => {
    const price = levels.find((one) => wayOf(one) === next);
    if (!price || next === way || save.isPending) return;
    save.mutate({ level: price.level, model: price.named ? price.model : "", expectedRevision: view.profile_revision });
  };
  const asked = save.isPending ? levels.find((price) => price.level === save.variables?.level) : undefined;
  return (
    <>
      {levels.length > 1 && (
        <SegmentedControl
          legend={t("inside.ai")}
          labelledBy={heading}
          segments={ways.map((value) => ({ value, label: t(`inside.ai.${value}`), icon: ICON[value] }))}
          value={way}
          onSelect={pick}
          busy={asked ? wayOf(asked) : null}
        />
      )}
      {way && now ? (
        <p className="text-sm">
          {t(`inside.ai.means.${way}`, { model: now.title })}{" "}
          {pays === "subscription"
            ? t("inside.ai.plan")
            : pays === "use" &&
              now.about_usd !== null &&
              (now.about_usd < 0.005
                ? t("inside.ai.aboutLittle")
                : t("inside.ai.about", { money: cents(now.about_usd) }))}
        </p>
      ) : view.runs_as?.model ? (
        <p className="text-sm">{t("inside.ai.own", { model: view.runs_as.model })}</p>
      ) : (
        <p className="text-sm text-muted-foreground">{t("inside.ai.none")}</p>
      )}
      {view.problem && <p className="text-sm text-warn">{t("intelligence.problem", { problem: view.problem })}</p>}
      {save.isError && (
        <p role="alert" className="text-sm">
          {t("inside.ai.failed", { reason: save.error.message })}
        </p>
      )}
      {most}
    </>
  );
}
