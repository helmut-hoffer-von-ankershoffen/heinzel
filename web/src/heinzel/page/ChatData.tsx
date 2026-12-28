// What this Heinzel may read of your data in the chat without asking (ADR 0193): each Always with its date and each hour
// with its end, a way to take them back, and what it went without while nobody was there to ask. A yes is only given in
// the chat, on hz's own card. A part of "What it may use" on its page.
import { useId, useRef } from "react";
import { useDataRights, useTakeBackData } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { when } from "./when";

const named = (kind: string) => kind.slice(0, 1).toUpperCase() + kind.slice(1);

export function ChatData({ sessionId, name }: { readonly sessionId: string; readonly name: string }) {
  const heading = useId();
  const title = useRef<HTMLHeadingElement>(null);
  const rights = useDataRights(sessionId);
  const back = useTakeBackData(sessionId);
  const { allowed = [], hours = [], missed = [], kept_in: keptIn } = rights.data ?? {};
  const may = [
    ...allowed.map(({ kind, since }) => ({ kind, says: t("page.dataSince", { when: when(since) ?? "" }) })),
    ...hours.map(({ kind, until }) => ({ kind, says: t("page.dataUntil", { when: when(until) ?? "" }) })),
  ];
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-2">
      <h3 id={heading} ref={title} tabIndex={-1} className="text-sm font-medium outline-none">
        {t("page.data")}
      </h3>
      {rights.isPending && <p className="text-sm text-muted-foreground">{t("state.loading")}</p>}
      {rights.isError && (
        <p role="alert" className="text-sm">
          {t("page.dataLoadError")}
        </p>
      )}
      {rights.data && may.length === 0 && (
        <p className="text-sm text-muted-foreground">{t("page.dataNone", { name })}</p>
      )}
      {may.length > 0 && (
        <ul className="flex flex-col gap-2">
          {may.map(({ kind, says }) => (
            <li key={kind} className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
              <span className="font-medium">{named(t(`data.kind.${kind}`))}</span>
              <span className="text-muted-foreground">{says}</span>
              <Button
                type="button"
                size="sm"
                data-pane-action
                className="ml-auto"
                aria-label={t("page.dataTakeBackLabel", { kind: t(`data.kind.${kind}`) })}
                disabled={back.isPending}
                onClick={() => back.mutate(kind, { onSuccess: () => title.current?.focus() })}
              >
                {t("page.dataTakeBack")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {missed.map(({ kind, at }) => (
        <p key={kind} className="text-sm text-warn">
          {t("page.dataMissed", { when: when(at) ?? "", kind: t(`data.kind.${kind}`) })}
        </p>
      ))}
      {keptIn && <p className="text-sm text-warn">{t("page.dataKeptIn", { when: when(keptIn) ?? "" })}</p>}
      {back.isSuccess && (
        <p role="status" className="text-sm text-muted-foreground">
          {t("page.dataTakenBack", { name })}
        </p>
      )}
      {back.isError && (
        <p role="alert" className="text-sm">
          {t("page.dataTakeBackError")}
        </p>
      )}
    </section>
  );
}
