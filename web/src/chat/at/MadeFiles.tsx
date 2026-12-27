// The files an answer made or changed, under its words (ADR 0232): look at one, save it, or bring back what it was.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Download, FileX, History, Undo2 } from "lucide-react";
import { lazy, Suspense, useRef, useState } from "react";
import { api, type SchemaMadeFile, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { ThingSign } from "@/chat/add/AddedRow";
import type { Thing } from "@/chat/add/types";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { dayHeading, timeOfDay } from "@/lib/dayTime";
import { saveFile } from "./save";

const BigView = lazy(() => import("@/chat/add/BigView"));
/** So many stand there at once; a program may leave dozens. */
const SHOWN = 4;

export function MadeFiles({ sessionId, made }: { sessionId: string; made?: SchemaMadeFile[] | null }) {
  const [looked, setLooked] = useState<Thing | null>(null);
  const [all, setAll] = useState(false);
  const opener = useRef<HTMLElement | null>(null);
  if (!made?.length) return null;
  const shown = all ? made : made.slice(0, SHOWN);
  return (
    <>
      <ul aria-label={t("made.list")} className="my-2 grid max-w-md grid-cols-1 gap-1.5">
        {shown.map((file) => (
          <li key={file.id}>
            <Made
              sessionId={sessionId}
              file={file}
              onLook={(thing) => {
                opener.current = document.activeElement as HTMLElement | null;
                setLooked(thing);
              }}
            />
          </li>
        ))}
      </ul>
      {shown.length < made.length && (
        <Button type="button" variant="ghost" className="mt-1 pointer-coarse:min-h-11" onClick={() => setAll(true)}>
          {t("made.more", { count: made.length - shown.length })}
        </Button>
      )}
      {looked && (
        <Suspense fallback={null}>
          <BigView sessionId={sessionId} thing={looked} opener={opener} onClose={() => setLooked(null)} />
        </Suspense>
      )}
    </>
  );
}

function Made({
  sessionId,
  file,
  onLook,
}: {
  sessionId: string;
  file: SchemaMadeFile;
  onLook: (thing: Thing) => void;
}) {
  const client = useQueryClient();
  const { name, thing } = file;
  const save = useMutation({
    mutationFn: async (id: string) =>
      saveFile(
        await unwrap(api.GET("/heinzel/made-file", { params: { query: { session_id: sessionId, file: id } } })),
        name,
      ),
  });
  const undo = useMutation({
    mutationFn: () => unwrap(api.POST("/heinzel/made-undo", { body: { session_id: sessionId, made: file.id } })),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) }),
  });
  const undone = file.undone || undo.data?.undone === true;
  const failed = save.error ?? undo.error;
  const kept = thing?.here ? thing : null;
  const words = (
    <>
      <span className="grid size-9 shrink-0 place-items-center rounded-md bg-muted">
        {kept ? <ThingSign kind={kept.kind} className="size-5" /> : <FileX aria-hidden="true" className="size-5" />}
      </span>
      <span className="min-w-0 flex-1 text-left text-xs">
        <span className="block truncate font-medium text-sm">{name}</span>
        <span className="block truncate font-normal text-muted-foreground">
          {[
            undone ? t("made.undone") : t(`made.${file.what}`),
            !undone && ((file.version ?? 1) > 1 || file.versions?.length)
              ? t("made.version", { number: file.version ?? 1 })
              : "",
            file.where,
          ]
            .filter(Boolean)
            .join(", ")}
        </span>
      </span>
    </>
  );
  return (
    <div className="rounded-lg border border-border bg-card p-1">
      <div className="flex items-center gap-1">
        {kept && kept.kind !== "file" ? (
          <Button
            type="button"
            variant="ghost"
            className="h-auto min-h-11 min-w-0 flex-1 justify-start gap-2 p-1"
            aria-label={t("made.open", { name })}
            onClick={() => onLook(kept)}
          >
            {words}
          </Button>
        ) : (
          <div className="flex min-h-11 min-w-0 flex-1 items-center gap-2 p-1">{words}</div>
        )}
        {kept && (
          <Button
            type="button"
            variant="ghost"
            className="pointer-coarse:min-h-11"
            aria-label={t("made.save", { name })}
            disabled={save.isPending}
            onClick={() => save.mutate(kept.id)}
          >
            <Download aria-hidden="true" />
            {t("made.save.short")}
          </Button>
        )}
      </div>
      <div className="flex flex-wrap items-center empty:hidden">
        {file.can_undo && !undone && (
          <Button
            type="button"
            variant="ghost"
            className="pointer-coarse:min-h-11"
            aria-label={t("made.undo", { name })}
            disabled={undo.isPending}
            onClick={() => undo.mutate()}
          >
            <Undo2 aria-hidden="true" />
            {t("made.undo.short")}
          </Button>
        )}
        <Versions sessionId={sessionId} file={file} />
      </div>
      {failed && (
        <p role="alert" className="px-2 pb-1 text-sm">
          {t("made.failed", { why: failed.message })}
        </p>
      )}
    </div>
  );
}

/** The states of a file, on its newest card: one press makes it an earlier one again, and none of them is lost. */
function Versions({ sessionId, file }: { sessionId: string; file: SchemaMadeFile }) {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const back = useMutation({
    mutationFn: (made: string) => unwrap(api.POST("/heinzel/made-back", { body: { session_id: sessionId, made } })),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) }),
  });
  const versions = file.versions ?? [];
  if (versions.length === 0) return null;
  return (
    <>
      <Button
        type="button"
        variant="ghost"
        className="pointer-coarse:min-h-11"
        aria-expanded={open}
        aria-label={t("made.versions", { name: file.name })}
        onClick={() => setOpen(!open)}
      >
        <History aria-hidden="true" />
        {t("made.versions.short")}
      </Button>
      {open && (
        <ul aria-label={t("made.versions", { name: file.name })} className="grid w-full gap-1 px-2 pb-1 text-sm">
          {versions.map(({ id, number, at, now }) => (
            <li key={id} className="flex min-h-9 items-center justify-between gap-2 pointer-coarse:min-h-11">
              <span>{t("made.version.row", { number, at: `${dayHeading(at)}, ${timeOfDay(at)}` })}</span>
              {now ? (
                <span className="px-3 text-muted-foreground text-xs">{t("made.version.now")}</span>
              ) : (
                <Button
                  type="button"
                  variant="ghost"
                  className="pointer-coarse:min-h-11"
                  aria-label={t("made.back", { number, name: file.name })}
                  disabled={back.isPending}
                  onClick={() => back.mutate(id)}
                >
                  {t("made.back.short")}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {back.error && (
        <p role="alert" className="w-full px-2 pb-1 text-sm">
          {t("made.failed", { why: back.error.message })}
        </p>
      )}
    </>
  );
}
