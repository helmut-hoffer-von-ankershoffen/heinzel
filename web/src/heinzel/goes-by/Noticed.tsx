// Below the answer that was the first to meet it: an instruction file that somebody else than the person changed waits
// for their yes. One quiet line for each, and none any more once it is answered or the file is another one.
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { t } from "@/i18n";
import { Different } from "./Changes";
import { asksWords, type Row, useFileText, useGoesBy, usePressFile } from "./list";

type Props = {
  sessionId: string;
  /** The fingerprints of the texts this answer met. */
  noticed: readonly string[];
  newest: string;
};

export function Noticed({ sessionId, noticed, newest }: Readonly<Props>) {
  const rows = useGoesBy(sessionId, newest).data?.rows ?? [];
  const waiting = rows.filter(({ state, digest }) => state === "waits" && noticed.includes(digest));
  if (waiting.length === 0) return null;
  return (
    <ul className="flex flex-col gap-2">
      {waiting.map((row) => (
        <One key={`${row.folder}/${row.path}`} sessionId={sessionId} row={row} />
      ))}
    </ul>
  );
}

function One({ sessionId, row }: Readonly<{ sessionId: string; row: Row }>) {
  const press = usePressFile(sessionId);
  const [open, setOpen] = useState(false);
  const { folder, path, digest } = row;
  return (
    <li data-noticed="" className="flex min-w-0 flex-col gap-1.5">
      <p className="text-muted-foreground text-xs [overflow-wrap:anywhere]">{asksWords(row, true)}</p>
      <div className="flex flex-wrap items-center gap-1">
        <Button type="button" data-pane-action size="sm" aria-expanded={open} onClick={() => setOpen((was) => !was)}>
          {t(row.goes_on ? "goesBy.see" : "goesBy.read")}
        </Button>
        <Button
          type="button"
          data-pane-action
          size="sm"
          disabled={press.isPending}
          aria-label={t("goesBy.yesName", { file: path })}
          onClick={() => press.mutate({ do: "yes", folder, path, digest })}
        >
          {t("goesBy.yes")}
        </Button>
      </div>
      {open && <Text sessionId={sessionId} row={row} />}
      {press.isError && (
        <p role="alert" className="text-xs">
          {t("goesBy.pressFailed", { reason: reasonOf(press.error) })}
        </p>
      )}
    </li>
  );
}

function Text({ sessionId, row }: Readonly<{ sessionId: string; row: Row }>) {
  const read = useFileText(sessionId, row);
  if (read.data) return <Different before={read.data.before} after={read.data.after} />;
  return read.isError ? (
    <p role="alert" className="text-xs">
      {t("goesBy.changesFailed")}
    </p>
  ) : (
    <p role="status" className="text-xs">
      {t("state.loading")}
    </p>
  );
}
