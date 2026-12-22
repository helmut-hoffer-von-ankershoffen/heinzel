// A proposed action as a card in a chat: it runs only on Confirm (ADR 0045). Every review names the reads it rests on:
// while one of them failed, what it shows may be decided or changed already, so it can be read but not decided.
import { Check, RefreshCw, X } from "lucide-react";
import { type ReactNode, useId } from "react";
import type { SchemaChatAction } from "@/api/client";
import { type Read, standing } from "@/api/standing";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { clock } from "@/layout/agendaModel";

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

export function ActionCard({
  action,
  busy,
  onDecide,
  onAuthorizeMcp,
  proposalTitle,
  reviewDetails,
  reads,
}: {
  action: SchemaChatAction;
  busy: boolean;
  onDecide: (confirm: boolean) => void;
  onAuthorizeMcp?: () => void;
  proposalTitle?: string;
  reviewDetails?: ReactNode;
  /** What this review was read from; required, so that no card forgets it. */
  reads: readonly ReviewRead[];
}) {
  const titleId = useId();
  return (
    <li className="rounded-lg border border-warn bg-muted p-3 text-sm">
      <section aria-labelledby={titleId}>
        <h3 id={titleId} className="font-semibold">
          {proposalTitle ?? t("chat.proposal")}
        </h3>
        <p className="mt-1 text-xs text-muted-foreground">{t("chat.proposalHelp")}</p>
        <code className="mt-2 block break-all rounded bg-background p-2 text-xs">{action.command}</code>
        {reviewDetails ??
          (Object.keys(action.arguments ?? {}).length > 0 && (
            <>
              <p className="mt-2 text-xs text-muted-foreground">{t("chat.arguments")}</p>
              <pre className="mt-1 overflow-x-auto whitespace-pre-wrap break-all rounded bg-background p-2 text-xs">
                {JSON.stringify(action.arguments, null, 2)}
              </pre>
            </>
          ))}
        <ReviewDecision reads={reads}>
          <div className="mt-2 flex gap-2">
            {onAuthorizeMcp && (
              <Button size="sm" variant="outline" disabled={busy} onClick={onAuthorizeMcp}>
                {action.mcp_authorized ? t("chat.refreshMcpAuthorization") : t("chat.authorizeMcp")}
              </Button>
            )}
            {action.mcp_authorized && <span role="status">{t("chat.authorizedMcp")}</span>}
            <Button size="sm" disabled={busy} onClick={() => onDecide(true)}>
              <Check aria-hidden />
              {t("chat.confirm")}
            </Button>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => onDecide(false)}>
              <X aria-hidden />
              {t("chat.decline")}
            </Button>
          </div>
        </ReviewDecision>
      </section>
    </li>
  );
}
