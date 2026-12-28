// One command or sub-Heinzel, at work ("Now") or ended ("Done"): its name, how it stands, and opened all it said and did.
import { Bot, SquareTerminal } from "lucide-react";
import { type ReactNode, useState } from "react";
import type { SchemaDoneWork } from "@/api/schema";
import { t } from "@/i18n";
import { NotYet, Row } from "../Block";
import { cents } from "../money";
import { CallList } from "./CallRow";
import { FileRow } from "./FileRow";
import { Kept, Older, Quiet, Under } from "./Pieces";
import { useWork } from "./read";
import { facts, forWhat, lasted, when } from "./words";

/** What a sub-Heinzel cost; a command costs nothing. */
function cost({ kind, billing, cost_usd }: SchemaDoneWork): string {
  if (kind === "command") return "";
  if (billing === "plan") return t("done.work.plan");
  return cost_usd == null ? t("done.work.noCost") : cents(cost_usd);
}

function Opened({ sessionId, work, retired }: Readonly<{ sessionId: string; work: SchemaDoneWork; retired: boolean }>) {
  const read = useWork(sessionId, work.id);
  const parts = (read.data?.pages ?? []).flatMap(({ opened }) => opened ?? []);
  const [last] = parts;
  const helper = work.kind === "helper";
  const text = parts
    .map((part) => part.text)
    .reverse()
    .join("\n");
  const [files, steps] = [last?.files ?? [], last?.steps ?? []];
  return (
    <Under>
      <Quiet>
        {facts(
          work.why && forWhat(work.why),
          when(work.started),
          !helper && last?.folder,
          work.model && (work.effort ? t("done.work.model", { model: work.model, effort: work.effort }) : work.model),
        )}
      </Quiet>
      {work.ended && work.state !== "done" && <Quiet>{work.words}</Quiet>}
      {last ? (
        <>
          {last.line && (
            <Kept title={t(helper ? "done.work.task" : "done.work.line")} mono={!helper}>
              {last.line}
            </Kept>
          )}
          {last.outside && <Quiet>{t("done.outside")}</Quiet>}
          <Older read={read} label={t("done.work.earlier")} />
          {text ? (
            <Kept title={t(helper ? "done.work.answer" : "done.work.output")} mono={!helper}>
              {text}
            </Kept>
          ) : (
            work.ended && <Quiet>{t(helper ? "done.work.noAnswer" : "done.work.silent")}</Quiet>
          )}
          {!last.whole && <Quiet>{t("done.cut")}</Quiet>}
          {parts.some(({ hidden }) => hidden) && <Quiet>{t("done.hidden")}</Quiet>}
          {files.length > 0 && (
            <div className="flex min-w-0 flex-col gap-1">
              <p className="text-xs font-medium text-muted-foreground">{t("done.work.files")}</p>
              <ul className="flex flex-col">
                {files.map((file) => (
                  <FileRow key={file.id} sessionId={sessionId} file={file} retired={retired} />
                ))}
              </ul>
            </div>
          )}
          {steps.length > 0 && (
            <div className="flex min-w-0 flex-col gap-1">
              <p className="text-xs font-medium text-muted-foreground">{t("done.work.steps")}</p>
              <CallList sessionId={sessionId} calls={steps} />
            </div>
          )}
        </>
      ) : (
        <NotYet read={read} failed={t("done.unread")} />
      )}
    </Under>
  );
}

export function WorkRow({
  sessionId,
  work,
  retired,
  end,
}: Readonly<{
  sessionId: string;
  work: SchemaDoneWork;
  retired: boolean;
  /** Stands beside the row, such as "Stop" while it is at work. */
  end?: ReactNode;
}>) {
  const [open, setOpen] = useState(false);
  const how = t(`done.work.${work.state}`);
  return (
    <li className="flex flex-col">
      <div className="flex items-start gap-1">
        <div className="min-w-0 flex-1 [&>button]:w-[calc(100%+1rem)]">
          <Row
            icon={work.kind === "helper" ? Bot : SquareTerminal}
            title={work.name}
            note={facts(
              t(`done.work.${work.kind}`),
              work.ended
                ? t("done.work.after", { how, time: lasted(work.seconds) })
                : `${how} ${t("done.work.for", { time: lasted(work.seconds) })}`,
              work.ended && when(work.ended),
              work.ended && cost(work),
              !work.ended && work.words,
            )}
            expanded={open}
            onClick={() => setOpen(!open)}
          />
        </div>
        {end}
      </div>
      {open && <Opened sessionId={sessionId} work={work} retired={retired} />}
    </li>
  );
}
