// What changed about a Heinzel, on its page (ADR 0194): when, who, why, before and after, and Undo. What it may use is
// not among it: that is given on a card and taken back above.
import { useEffect, useId, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { type HeinzelChange, useHeinzelChanges } from "./changes";
import { Part } from "./JobAsk";
import { AfterReading } from "./QuestionCard";
import { useHeinzelJobs } from "./queries";
import { UndoChange } from "./UndoChange";
import { momentWords } from "./when";
import { lines, seen } from "./words";

/** How many stand there before "Show all". */
const FIRST = 5;

function who({ by, asked, undoes, through }: HeinzelChange, name: string, when: string): string {
  if (undoes.length > 0) return t("changes.undid", { when });
  if (by === "person" && through) return t("changes.through", { name: seen(through), when });
  if (by === "person") return t("changes.you", { when });
  return t(asked ? "changes.asked" : "changes.itself", { name, when });
}

function Change({
  sessionId,
  name,
  zone,
  change,
}: {
  sessionId: string;
  name: string;
  zone: string | undefined;
  change: HeinzelChange;
}) {
  return (
    <li className="flex min-w-0 flex-col gap-2 rounded-lg border border-border bg-card p-3 text-sm">
      <div className="flex min-w-0 flex-col gap-0.5">
        <p className="text-xs text-muted-foreground">{who(change, name, momentWords(change.at, zone))}</p>
        <p className="[overflow-wrap:anywhere]">{seen(change.line)}</p>
      </div>
      {change.after_reading && <AfterReading />}
      {change.why && (
        <figure className="flex flex-col gap-0.5">
          <figcaption className="text-xs font-medium text-muted-foreground">
            {t("jobs.ask.itsReason", { name })}
          </figcaption>
          <blockquote className="border-l-2 border-border pl-3 whitespace-pre-wrap [overflow-wrap:anywhere]">
            {lines(change.why)}
          </blockquote>
        </figure>
      )}
      {change.kind !== "made" && change.parts.length > 0 && (
        <details>
          <summary className="cursor-pointer text-xs text-muted-foreground">{t("changes.more")}</summary>
          <div className="mt-2 flex flex-col gap-3">
            {change.parts.map(({ what, was, now }) => (
              <Part
                key={what}
                label={t(`changes.part.${what}`)}
                now={lines(now) || t("changes.nothing")}
                before={lines(was) || t("changes.nothing")}
              />
            ))}
          </div>
        </details>
      )}
      <UndoChange sessionId={sessionId} change={change} />
    </li>
  );
}

export function ChangesSection({
  sessionId,
  name,
  revision,
  bare = false,
}: {
  sessionId: string;
  name: string;
  /** Below a line that names it already. */
  bare?: boolean;
  /** Moves when its name or look is saved: that is a change too. */
  revision: number;
}) {
  const query = useHeinzelChanges(sessionId, true);
  const zone = useHeinzelJobs(sessionId).data?.zone;
  const title = useId();
  const [all, setAll] = useState(false);
  const { refetch } = query;
  const known = useRef(revision);
  useEffect(() => {
    if (known.current !== revision) void refetch();
    known.current = revision;
  }, [revision, refetch]);
  const changes = query.data?.changes ?? [];
  if (!query.isError && changes.length === 0) return null; // nothing has changed yet: nothing to read
  const shown = all ? changes : changes.slice(0, FIRST);
  return (
    <section aria-labelledby={title} className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <h2 id={title} className={bare ? "sr-only" : "text-base font-semibold"}>
          {t("changes.title")}
        </h2>
        {changes.length > 0 && <p className="text-sm text-muted-foreground">{t("changes.help", { name })}</p>}
      </div>
      {query.isError && changes.length === 0 ? (
        <p role="alert" className="text-sm">
          {t("changes.unavailable")}
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {shown.map((change) => (
            <Change key={change.change_id} sessionId={sessionId} name={name} zone={zone} change={change} />
          ))}
        </ul>
      )}
      {shown.length < changes.length && (
        <Button type="button" data-pane-action className="self-start" onClick={() => setAll(true)}>
          {t("changes.all", { count: changes.length })}
        </Button>
      )}
      {all && query.data?.more && <p className="text-xs text-muted-foreground">{t("changes.older")}</p>}
    </section>
  );
}
