// A proposed action as a card in a chat: who wants to do what, with every value, and it runs only on Do it (ADR 0045,
// 0193). Every review names the reads it rests on: while one of them failed, what it shows may be decided or changed
// already, so it can be read but not decided.
import { Check, RefreshCw, X } from "lucide-react";
import { type ReactNode, useId } from "react";
import type { SchemaActionValue, SchemaChatAction } from "@/api/client";
import { type Read, standing } from "@/api/standing";
import { Button } from "@/components/ui/button";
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

/** Every value it would do it with, by name and in full: a person decides about all of it, so nothing is cut. hz's own
 * word for a value that is none, "empty" or "nothing", looks unlike a text that says so. */
function Values({ values }: { values: readonly SchemaActionValue[] }) {
  if (values.length === 0) return null;
  return (
    <dl className="mt-2 space-y-2 rounded bg-background p-2">
      {values.map((each) => (
        <div key={each.name}>
          <dt className="text-xs text-muted-foreground">{each.name}</dt>
          <dd
            className={cn("whitespace-pre-wrap [overflow-wrap:anywhere]", each.own && "text-muted-foreground italic")}
          >
            {each.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

const UNSEEN = /(?!\n)[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}\p{Default_Ignorable_Code_Point}\u2800]/gu;

/** The exact arguments, with every character nobody sees written the way JSON does, `\u202e`. */
function exactly(given: object) {
  const unit = (each: string) => `\\u${each.charCodeAt(0).toString(16).padStart(4, "0")}`;
  return JSON.stringify(given, null, 2).replace(UNSEEN, (found) => found.split("").map(unit).join(""));
}

/** What only somebody who looks closer needs: the command, the operation's name, the ids and the exact arguments. */
function Details({ action }: { action: SchemaChatAction }) {
  return (
    <details className="mt-3 text-xs text-muted-foreground">
      <summary className="cursor-pointer">{t("chat.details")}</summary>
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
  onAuthorizeMcp,
  name,
  proposalTitle,
  reviewDetails,
  reads,
}: {
  action: SchemaChatAction;
  busy: boolean;
  onDecide: (confirm: boolean) => void;
  onAuthorizeMcp?: () => void;
  /** Who wants it; the title is then hz's own sentence about the operation, never the model's (ADR 0193). */
  name?: string;
  proposalTitle?: string;
  reviewDetails?: ReactNode;
  /** What this review was read from; required, so that no card forgets it. */
  reads: readonly ReviewRead[];
}) {
  const titleId = useId();
  const who = name ?? t("chat.yourHeinzel");
  const wish = action.does ? t("chat.wants", { name: who, does: action.does }) : t("chat.wantsUnknown", { name: who });
  return (
    <li ref={useFollows()} className="rounded-lg border border-warn bg-muted p-3 text-sm">
      <section aria-labelledby={titleId}>
        <h3 id={titleId} className="font-semibold [overflow-wrap:anywhere]">
          {proposalTitle ?? wish}
        </h3>
        {!proposalTitle && action.more && <p className="mt-1">{action.more}</p>}
        {!proposalTitle && !action.does && (
          <code className="mt-2 block rounded bg-background p-2 text-xs [overflow-wrap:anywhere]">
            {action.command}
          </code>
        )}
        {reviewDetails ?? <Values values={action.values ?? []} />}
        <p className="mt-2 text-xs text-muted-foreground">{t("chat.onlyOnPress", { button: t("chat.doIt") })}</p>
        <ReviewDecision reads={reads}>
          <div className="mt-2 flex flex-wrap gap-2">
            {onAuthorizeMcp && (
              <Button size="sm" variant="outline" disabled={busy} onClick={onAuthorizeMcp}>
                {action.mcp_authorized ? t("chat.refreshMcpAuthorization") : t("chat.authorizeMcp")}
              </Button>
            )}
            {action.mcp_authorized && <span role="status">{t("chat.authorizedMcp")}</span>}
            <Button size="sm" data-pane-action disabled={busy} onClick={() => onDecide(true)}>
              <Check aria-hidden />
              {t("chat.doIt")}
            </Button>
            <Button size="sm" variant="outline" data-pane-action disabled={busy} onClick={() => onDecide(false)}>
              <X aria-hidden />
              {t("chat.dont")}
            </Button>
          </div>
        </ReviewDecision>
        <Details action={action} />
      </section>
    </li>
  );
}
