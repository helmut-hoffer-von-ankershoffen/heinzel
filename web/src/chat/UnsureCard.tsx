// A press of which nobody knows whether it did its work: the answer got lost, or hz ended in the middle (ADR 0197). hz
// looks itself where it can, and does it again only on a press that says "anyway".
import { useEffect, useId, useRef } from "react";
import type { SchemaChatAction } from "@/api/client";
import { Details, ReviewDecision, type ReviewRead, Values } from "@/chat/ActionCard";
import { FirstAnswer } from "@/chat/FirstAnswer";
import { onFirstClick } from "@/chat/firstClick";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { CARD, CardHead } from "@/heinzel/jobs/QuestionCard";
import { when } from "@/heinzel/page/when";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

/** What went out since the press, for the person to judge by: hz's own mark was on none of it. */
function InSent({ looked, sent }: { looked: string; sent: NonNullable<SchemaChatAction["in_sent"]> }) {
  const since = sent.since ?? [];
  if (!sent.sees) return <p>{t("unsure.blind", { when: looked })}</p>;
  if (since.length === 0) return <p>{t("unsure.nothing", { when: looked })}</p>;
  return (
    <div>
      <p>{t("unsure.since", { when: looked })}</p>
      <ul className="mt-1 list-disc space-y-1 pl-5">
        {since.map(({ whom, at, subject }) => (
          <li key={`${at}-${whom.join()}-${subject}`} className="[overflow-wrap:anywhere]">
            {t("unsure.line", { whom: whom.join(", "), when: when(at) ?? "", subject })}
          </li>
        ))}
      </ul>
      {!!sent.more && <p className="mt-1">{t("unsure.more", { count: sent.more })}</p>}
    </div>
  );
}

export function UnsureCard({
  action,
  busy,
  onLook,
  onAgain,
  onLeave,
  reads,
  pressed,
  look = {},
  place,
}: {
  action: SchemaChatAction;
  busy: boolean;
  onLook: () => void;
  onAgain: () => void;
  onLeave: () => void;
  reads: readonly ReviewRead[];
  /** Whether it was pressed just now, here: then the person is told at once. */
  pressed: boolean;
  look?: HeinzelLook;
  /** The computer where it alone can be done again; nothing when that goes from here. */
  place?: string;
}) {
  const title = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const letter = action.letter;
  const at = when(action.decided);
  const looked = when(action.looked);
  useEffect(() => {
    if (pressed) heading.current?.focus();
  }, [pressed]);
  return (
    <li>
      <section data-asks-you="" aria-labelledby={title} className={cn(CARD, "border-warn")}>
        <CardHead id={title} look={look} heading={heading}>
          {letter ? t("unsure.sent") : t("unsure.done")}
        </CardHead>
        <p className="[overflow-wrap:anywhere]">{action.result}</p>
        {looked && action.in_sent && <InSent looked={looked} sent={action.in_sent} />}
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          {letter && (
            <>
              <dt className="text-muted-foreground">{t("letter.for")}</dt>
              <dd className="[overflow-wrap:anywhere]">{letter.whom.join(", ")}</dd>
            </>
          )}
          {letter?.mailbox && (
            <>
              <dt className="text-muted-foreground">{t("letter.from")}</dt>
              <dd className="[overflow-wrap:anywhere]">{letter.mailbox}</dd>
            </>
          )}
          {letter?.subject && (
            <>
              <dt className="text-muted-foreground">{t("letter.about")}</dt>
              <dd className="[overflow-wrap:anywhere]">{letter.subject}</dd>
            </>
          )}
          {at && (
            <>
              <dt className="text-muted-foreground">{t("letter.pressed")}</dt>
              <dd>{at}</dd>
            </>
          )}
        </dl>
        {action.note && <p className="font-medium text-warn [overflow-wrap:anywhere]">{action.note}</p>}
        <FirstAnswer before={action.before} />
        {letter ? (
          <p className="rounded-md border border-border bg-background p-3 whitespace-pre-wrap [overflow-wrap:anywhere]">
            {letter.text}
          </p>
        ) : (
          <p className="[overflow-wrap:anywhere]">{action.does}</p>
        )}
        <Values values={(letter ? letter.more : action.values) ?? []} />
        {place && <p>{t("there.againThere", { place })}</p>}
        <ReviewDecision reads={reads}>
          <div className="flex flex-wrap items-center gap-2">
            {action.can_look && (
              <Button type="button" variant="solid" data-pane-action disabled={busy} onClick={onLook}>
                {t("unsure.look")}
              </Button>
            )}
            {!place && (
              <Button type="button" variant="outline" data-pane-action disabled={busy} onClick={onFirstClick(onAgain)}>
                {letter ? t("unsure.sendAgain") : t("unsure.doAgain")}
              </Button>
            )}
            <Button type="button" variant="outline" data-pane-action disabled={busy} onClick={onFirstClick(onLeave)}>
              {t("unsure.leave")}
            </Button>
          </div>
        </ReviewDecision>
        <Details action={action} />
      </section>
    </li>
  );
}
