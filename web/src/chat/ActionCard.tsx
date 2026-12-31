// A proposed action as a card in a chat: who wants to do what, with every value, and it runs only on Do it (ADR 0045,
// 0193). Every review names the reads it rests on: while one of them failed, what it shows may be decided or changed
// already, so it can be read but not decided.
import { ChevronRight, PencilLine, RefreshCw } from "lucide-react";
import { type ReactNode, useId } from "react";
import type { SchemaChatAction } from "@/api/client";
import { type Read, standing } from "@/api/standing";
import { actOf, isRecipient, lacksRecipient, saysAll, wishOf } from "@/chat/acts";
import { onFirstClick } from "@/chat/firstClick";
import { plainValues, type Value } from "@/chat/plainValue";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { CARD, CardHead } from "@/heinzel/jobs/QuestionCard";
import { t } from "@/i18n";
import { clock } from "@/layout/agendaModel";
import { useFollows } from "@/lib/useFollows";
import { cn } from "@/lib/utils";

export type ReviewRead = Read & { refetch: () => unknown };

/** The buttons that decide a review, or since when it is not fresh and a way to read it again. */
export function ReviewDecision({ reads, children }: { reads: readonly ReviewRead[]; children: ReactNode }) {
  const failed = reads.filter((read) => read.error);
  if (failed.length === 0) return children;
  const { since } = standing(...failed);
  return (
    <div role="status" className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
      <p>{since === null ? t("chat.reviewUnread") : t("view.notFresh", { time: clock(since, null) })}</p>
      <Button
        type="button"
        size="sm"
        variant="outline"
        onClick={() => {
          for (const read of failed) void read.refetch();
        }}
      >
        <RefreshCw aria-hidden />
        {t("chat.checkAgain")}
      </Button>
    </div>
  );
}

/** From here on a value stands below its name and not beside it. */
const LONG = 90;

/** Every value it would do it with, by name and in full: a person decides about all of it, so nothing is cut. A date is
 * said as people say it. What has no value says so in hz's own word, so that it never looks like a text. What the
 * Heinzel only assumed is marked, and `onChange` lets the person say how it is. */
export function Values({ values, onChange }: { values: readonly Value[]; onChange?: (name: string) => void }) {
  if (values.length === 0) return null;
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] items-baseline gap-x-3 gap-y-1.5 @lg/review:grid-cols-[repeat(2,fit-content(8rem)_minmax(0,1fr))]">
      {plainValues(values).map(({ name, value, own, guessed }) => {
        const long = value.length > LONG || value.includes("\n");
        return (
          <div key={name} className={cn(long ? "col-span-full flex flex-col gap-1" : "contents")}>
            <dt className="text-muted-foreground [overflow-wrap:anywhere]">{name}</dt>
            <dd
              className={cn(
                "whitespace-pre-wrap [overflow-wrap:anywhere]",
                own && "text-muted-foreground italic",
                long && "rounded-md border border-border bg-background p-3",
                guessed && onChange && "flex flex-wrap items-center gap-x-2",
              )}
            >
              {value}
              {guessed && onChange && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  data-pane-action
                  className="h-7 border-dashed font-normal text-muted-foreground"
                  aria-label={t("chat.card.guessed", { name })}
                  onClick={() => onChange(name)}
                >
                  {t("chat.card.guess")}
                  <PencilLine aria-hidden />
                </Button>
              )}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

const UNSEEN = /(?!\n)[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}\p{Default_Ignorable_Code_Point}\u2800]/gu;

/** The exact arguments, with every character nobody sees written the way JSON does, `\u202e`. */
function exactly(given: object) {
  const unit = (each: string) => `\\u${each.charCodeAt(0).toString(16).padStart(4, "0")}`;
  return JSON.stringify(given, null, 2).replace(UNSEEN, (found) => found.split("").map(unit).join(""));
}

/** What only somebody who looks closer needs: the command, the operation's name, the ids and the exact arguments, and
 * of a connected server's tool, which the card calls by what it does, the name. */
export function Details({ action }: { action: SchemaChatAction }) {
  const named = wishOf(action).through !== "";
  return (
    <details className="group/details -mt-1 -mb-2 text-xs text-muted-foreground">
      <summary className="flex min-h-8 w-fit cursor-pointer list-none items-center gap-1.5 rounded hover:text-foreground pointer-coarse:min-h-11 [&::-webkit-details-marker]:hidden">
        <ChevronRight aria-hidden className="size-3.5 shrink-0 group-open/details:rotate-90" />
        {t("chat.details")}
      </summary>
      {named && <p className="mt-2 [overflow-wrap:anywhere]">{t("chat.card.tool", { does: action.does })}</p>}
      <p className="mt-2">{t("chat.sameCommand")}</p>
      <code className="mt-1 block whitespace-pre-wrap rounded bg-background p-2 [overflow-wrap:anywhere]">
        {action.command}
      </code>
      <p className="mt-2 [overflow-wrap:anywhere]">
        {t("chat.operationName", { operation: `${action.module}.${action.operation}`, id: action.id })}
      </p>
      {Object.keys(action.arguments ?? {}).length > 0 && (
        <>
          <p className="mt-2">{t("chat.arguments")}</p>
          <pre className="mt-1 whitespace-pre-wrap rounded bg-background p-2 [overflow-wrap:anywhere]">
            {exactly(action.arguments ?? {})}
          </pre>
        </>
      )}
    </details>
  );
}

export function ActionCard({
  action,
  busy,
  onDecide,
  onTell,
  onAuthorizeMcp,
  name,
  look = {},
  proposalTitle,
  reviewDetails,
  reads,
  place,
}: {
  action: SchemaChatAction;
  busy: boolean;
  onDecide: (confirm: boolean) => void;
  /** Puts the beginning of a message into the field, for what the person has to say: whom, or how it really is. */
  onTell?: (words: string) => void;
  onAuthorizeMcp?: () => void;
  /** Who wants it; the title is then hz's own sentence about the operation, never the model's (ADR 0193). */
  name?: string;
  look?: HeinzelLook;
  proposalTitle?: string;
  reviewDetails?: ReactNode;
  /** What this review was read from; required, so that no card forgets it. */
  reads: readonly ReviewRead[];
  /** The other computer where its yes is pressed; here there is only the no. */
  place?: string;
}) {
  const titleId = useId();
  const who = name ?? t("chat.yourHeinzel");
  // What can't be carried out is not offered.
  const nobody = lacksRecipient(action);
  const act = actOf(action);
  const { does, through, final } = wishOf(action);
  const wish = does ? t("chat.wants", { name: who, does }) : t("chat.wantsUnknown", { name: who });
  return (
    <li ref={useFollows()}>
      <section
        data-asks-you=""
        aria-labelledby={titleId}
        className={cn(CARD, "border-warn [@media(max-height:400px)]:@container/review")}
      >
        <CardHead id={titleId} look={look}>
          {proposalTitle ?? wish}
        </CardHead>
        {!proposalTitle && through && (
          <p className="-mt-1 text-xs text-muted-foreground [overflow-wrap:anywhere]">
            {t("chat.card.through", { server: through })}
          </p>
        )}
        {action.note && <p className="[overflow-wrap:anywhere]">{action.note}</p>}
        {!proposalTitle && action.more && <p>{action.more}</p>}
        {!proposalTitle && !action.does && (
          <code className="block rounded bg-background p-2 text-xs [overflow-wrap:anywhere]">{action.command}</code>
        )}
        {reviewDetails ?? (
          <Values
            // Nobody to get it is said in a sentence below, not as an empty field.
            values={(action.values ?? []).filter(({ name, own }) => !(nobody && own && isRecipient(name)))}
            onChange={onTell && ((value) => onTell(t("chat.card.change", { name: value })))}
          />
        )}
        <ReviewDecision reads={reads}>
          {place && <p>{t("there.pressedThere", { place })}</p>}
          {nobody ? <p>{t("chat.card.noAddress")}</p> : final && <p>{final}</p>}
          <div className="flex flex-wrap items-center gap-2">
            {!nobody && !place && (
              <Button
                type="button"
                variant="solid"
                data-pane-action
                disabled={busy}
                onClick={onFirstClick(() => onDecide(true))}
              >
                {t(act?.yes ?? "chat.doIt")}
              </Button>
            )}
            {nobody && onTell && (
              <Button
                type="button"
                variant="solid"
                data-pane-action
                disabled={busy}
                onClick={() => onTell(t("chat.card.sendItTo"))}
              >
                {t("chat.card.tellWhom", { name: who })}
              </Button>
            )}
            <Button
              type="button"
              variant="outline"
              data-pane-action
              disabled={busy}
              onClick={onFirstClick(() => onDecide(false))}
            >
              {t("chat.dont")}
            </Button>
            {onAuthorizeMcp && (
              <Button type="button" variant="ghost" disabled={busy} onClick={onAuthorizeMcp}>
                {action.mcp_authorized ? t("chat.refreshMcpAuthorization") : t("chat.authorizeMcp")}
              </Button>
            )}
            {action.mcp_authorized && <span role="status">{t("chat.authorizedMcp")}</span>}
          </div>
        </ReviewDecision>
        {!(action.does && !through && saysAll(action)) && <Details action={action} />}
      </section>
    </li>
  );
}
