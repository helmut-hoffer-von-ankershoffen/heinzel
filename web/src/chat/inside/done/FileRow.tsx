// One file a Heinzel made, changed or deleted: opened it shows what is in it, what changed, and the way back.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FilePen, FilePlus2, FileX2, Undo2 } from "lucide-react";
import { useId, useState } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaDoneFile, SchemaDoneFileOpened, SchemaDoneLine } from "@/api/schema";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { NotYet, Row } from "../Block";
import { Kept, Older, Quiet, Under } from "./Pieces";
import { useChanges, useFile } from "./read";
import { became, facts, forWhat, often, when } from "./words";

const SIGNS = { made: FilePlus2, changed: FilePen, removed: FileX2 } as const;

/** Whose work it was and what for; when several were at work, that hz can't tell. */
function whose({ who, why }: SchemaDoneFile): string {
  const [only] = who;
  const asked = why && (why.by === "person" && why.asked ? t("done.files.asked", { asked: why.asked }) : forWhat(why));
  if (who.length > 1)
    return facts(
      t("done.files.unsure", {
        names: who
          .map(({ heinzel, name }) => t("done.files.whoAndWhat", { who: heinzel || t("done.files.gone"), what: name }))
          .join(", "),
      }),
      asked,
    );
  if (only?.helper) return t("done.files.byHelper", { helper: only.helper });
  if (why?.by === "job") return t("done.files.byJob", { job: why.job ?? "" });
  // The name of what hz's own tool did only repeats the change.
  return facts(only?.command && t("done.files.by", { what: only.name }), asked);
}

/** Whether the file was changed again after this change: bringing back what it was before takes that along. */
type Later = "none" | "all" | "any";
const UNDO = { none: "done.files.undo", all: "done.files.undoAll", any: "done.files.undoAny" } as const;
const BACK = { none: "done.files.back", all: "done.files.backAll", any: "done.files.backAny" } as const;

const undone = (file: SchemaDoneFile, last = false) =>
  file.restored &&
  t(file.what === "removed" ? "done.files.broughtBack" : last ? "done.files.undoneLast" : "done.files.undone");

const LINE = {
  "+": { look: "bg-ok/15", says: "done.files.added" },
  "-": { look: "bg-bad/15", says: "done.files.away" },
  " ": { look: "", says: null },
  "@": { look: "", says: null },
} as const;

function Different({ lines }: Readonly<{ lines: SchemaDoneLine[] }>) {
  const heading = useId();
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <p id={heading} className="text-xs font-medium text-muted-foreground">
        {t("done.files.different")}
      </p>
      <section
        aria-labelledby={heading}
        // biome-ignore lint/a11y/noNoninteractiveTabindex: a box that scrolls is reached by the keyboard
        tabIndex={0}
        className="max-h-80 overflow-auto rounded-md bg-muted py-2 font-mono text-xs"
      >
        {lines.map(({ sign, text }, index) => {
          const { look, says } = LINE[sign];
          return (
            <div
              // biome-ignore lint/suspicious/noArrayIndexKey: the lines of one change never move
              key={index}
              className={cn("flex gap-2 px-3 whitespace-pre-wrap [overflow-wrap:anywhere]", look)}
            >
              {sign === "@" ? (
                <>
                  <span aria-hidden>…</span>
                  <span className="sr-only">{t("done.files.skipped")}</span>
                </>
              ) : (
                <>
                  <span aria-hidden className="w-2 shrink-0 select-none">
                    {sign}
                  </span>
                  {says && <span className="sr-only">{t(says)}</span>}
                  <span className="min-w-0">{text}</span>
                </>
              )}
            </div>
          );
        })}
      </section>
    </div>
  );
}

function What({ file, opened }: Readonly<{ file: SchemaDoneFile; opened: SchemaDoneFileOpened }>) {
  const gone = file.what === "removed";
  if (gone ? !opened.kept_before : !opened.kept_after) return <Quiet>{t("done.files.noCopy")}</Quiet>;
  if (opened.kind === "picture")
    return (
      <img
        src={`data:image/jpeg;base64,${opened.picture}`}
        alt={t("done.files.picture", { path: file.path })}
        className="max-h-80 max-w-full self-start rounded-md object-contain"
      />
    );
  if (opened.kind === "other") return <Quiet>{t("done.files.other", { where: file.where })}</Quiet>;
  const lines = opened.lines ?? [];
  return (
    <>
      {lines.length > 0 && <Different lines={lines} />}
      {file.what === "changed" && !opened.kept_before && <Quiet>{t("done.files.noBefore")}</Quiet>}
      {file.what === "changed" && opened.kept_before && opened.whole === false && (
        <Quiet>{t("done.files.tooMuch")}</Quiet>
      )}
      {opened.text ? (
        <Kept title={t(gone ? "done.files.textThen" : "done.files.text")}>{opened.text}</Kept>
      ) : (
        <Quiet>{t("done.files.empty")}</Quiet>
      )}
      {file.what !== "changed" && opened.whole === false && <Quiet>{t("done.cut")}</Quiet>}
      {opened.hidden && <Quiet>{t("done.hidden")}</Quiet>}
    </>
  );
}

function Opened({
  sessionId,
  file,
  retired,
  later,
}: Readonly<{ sessionId: string; file: SchemaDoneFile; retired: boolean; later: Later }>) {
  const gone = file.what === "removed";
  const label = t((gone ? BACK : UNDO)[later]);
  const client = useQueryClient();
  const read = useFile(sessionId, file.id);
  const back = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/heinzel/space-restore", {
          body: { number: file.number, session_id: sessionId, folder: file.folder ?? "" },
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.heinzel.done.all(sessionId) }),
  });
  return (
    <Under>
      <Quiet>{whose(file)}</Quiet>
      {file.outside && <Quiet>{t("done.outside")}</Quiet>}
      {read.data ? <What file={file} opened={read.data} /> : <NotYet read={read} failed={t("done.unread")} />}
      {file.can_restore && !retired && (
        <Button
          type="button"
          data-pane-action
          size="sm"
          className="gap-1.5 self-start"
          aria-label={t("done.files.press", { what: label, path: file.path })}
          disabled={back.isPending}
          onClick={() => back.mutate()}
        >
          <Undo2 aria-hidden className="size-3.5" />
          {label}
        </Button>
      )}
      {back.isError && (
        <p role="alert" className="text-sm">
          {t(gone ? "done.files.backFailed" : "done.files.undoFailed", { reason: reasonOf(back.error) })}
        </p>
      )}
    </Under>
  );
}

/** Every change of a file, the newest first and open. */
function Changes({
  sessionId,
  file,
  retired,
}: Readonly<{ sessionId: string; file: SchemaDoneFile; retired: boolean }>) {
  const read = useChanges(sessionId, file.id);
  const changes = (read.data?.pages ?? []).flatMap(({ files }) => files ?? []);
  if (!read.data)
    return (
      <Under>
        <NotYet read={read} failed={t("done.unread")} />
      </Under>
    );
  return (
    <div className="flex min-w-0 flex-col gap-1 pb-2 pl-7">
      <ul className="flex flex-col">
        {changes.map((change, index) => (
          <ChangeRow
            key={change.id}
            sessionId={sessionId}
            file={change}
            retired={retired}
            first={index === 0}
            later={index > 0 || file.earlier?.later ? "all" : "none"}
          />
        ))}
      </ul>
      <Older read={read} />
    </div>
  );
}

/** One change of a file, whose name stands above. */
function ChangeRow({
  sessionId,
  file,
  retired,
  first,
  later,
}: Readonly<{ sessionId: string; file: SchemaDoneFile; retired: boolean; first: boolean; later: Later }>) {
  const [open, setOpen] = useState(first);
  return (
    <li className="flex flex-col">
      <Row
        icon={SIGNS[file.what]}
        title={facts(t(`done.files.${file.what}`), when(file.at))}
        note={undone(file)}
        expanded={open}
        onClick={() => setOpen(!open)}
      />
      {open && <Opened sessionId={sessionId} file={file} retired={retired} later={later} />}
    </li>
  );
}

/** A file with its newest state. If it had earlier ones it opens to all its changes, else to the only one. */
export function FileRow({
  sessionId,
  file,
  retired,
}: Readonly<{ sessionId: string; file: SchemaDoneFile; retired: boolean }>) {
  const [open, setOpen] = useState(false);
  // Below a command only its own change is known, not whether others came after it.
  const later = file.earlier ? (file.earlier.later ? "all" : "none") : "any";
  return (
    <li className="flex flex-col">
      <Row
        icon={SIGNS[file.what]}
        title={file.path}
        note={facts(
          became(file),
          file.restored ? undone(file, often(file)) : file.earlier?.later && t("done.files.later"),
        )}
        expanded={open}
        onClick={() => setOpen(!open)}
      />
      {open &&
        (often(file) ? (
          <Changes sessionId={sessionId} file={file} retired={retired} />
        ) : (
          <Opened sessionId={sessionId} file={file} retired={retired} later={later} />
        ))}
    </li>
  );
}
