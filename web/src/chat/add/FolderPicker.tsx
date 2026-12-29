// The folders of the computer hz runs on, one press per level. What a folder holds is only counted here; the Heinzel
// may use it from the press on, to look or to look and change, until it is taken back (ADR 0214).
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ChevronLeft, ChevronRight, Folder, LoaderCircle, X } from "lucide-react";
import { type RefObject, useEffect, useRef, useState } from "react";
import { ApiError } from "@/api/client";
import { keys } from "@/api/keys";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { tellOtherWindows } from "@/heinzel/changed";
import { LookOrChange } from "@/heinzel/folders/LookOrChange";
import { t } from "@/i18n";
import { takeFolder } from "./carry";
import { Sheet } from "./Sheet";
import { folder } from "./server";

/** hz counts no further. */
const COUNTED_TO = 5000;

export default function FolderPicker({
  sessionId,
  name,
  opener,
  onClose,
}: {
  sessionId: string;
  name: string;
  opener: RefObject<HTMLElement | null>;
  onClose: () => void;
}) {
  // The way in, so that the way back goes through the same folders.
  const [way, setWay] = useState<{ path: string; name: string }[]>([]);
  const at = way.at(-1) ?? null;
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState("");
  const [change, setChange] = useState(false);
  const list = useRef<HTMLUListElement>(null);
  const client = useQueryClient();
  const here = useQuery({
    queryKey: keys.heinzel.folders(at?.path ?? null),
    queryFn: () => folder(at?.path ?? null),
    placeholderData: (before) => before,
    retry: false,
  });
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new level begins at its top, with the focus in it
  useEffect(() => {
    if (here.isPlaceholderData) return;
    list.current?.scrollTo({ top: 0 });
    if (way.length) list.current?.querySelector<HTMLElement>("button")?.focus({ preventScroll: true });
  }, [at?.path, here.isPlaceholderData]);
  const { data } = here;
  const go = (next: { path: string; name: string }[]) => {
    setFailed("");
    setWay(next);
  };
  const before = way.at(-2);
  const { files = 0 } = data ?? {};
  const counted =
    files >= COUNTED_TO
      ? t("add.fold.most", { name, count: COUNTED_TO.toLocaleString("en") })
      : files === 1
        ? t("add.fold.one", { name })
        : files
          ? t("add.fold.count", { name, count: files.toLocaleString("en") })
          : t("add.fold.zero", { name });
  return (
    <Sheet
      title={at?.name ?? t("add.fold.title", { machine: data?.machine ?? "" })}
      line={at ? t("add.fold.title", { machine: data?.machine ?? "" }) : undefined}
      opener={opener}
      onClose={onClose}
    >
      <ul
        ref={list}
        aria-busy={here.isPlaceholderData}
        className="h-[min(22rem,50vh)] min-h-32 overflow-y-auto rounded-lg border border-border"
      >
        {at && (
          <li>
            <Button
              type="button"
              variant="ghost"
              className="h-11 w-full justify-start gap-3 rounded-none px-3 font-normal text-muted-foreground"
              onClick={() => go(way.slice(0, -1))}
            >
              <ChevronLeft aria-hidden="true" />
              {before ? t("add.fold.up", { name: before.name }) : t("add.fold.start")}
            </Button>
          </li>
        )}
        {data?.folders.map((entry) => (
          <li key={entry.path}>
            <Button
              type="button"
              data-nav-row=""
              variant="ghost"
              className="h-11 w-full justify-start gap-3 rounded-none px-3 font-normal"
              onClick={() => go([...way, entry])}
            >
              <Folder aria-hidden="true" className="text-icon" />
              <span className="min-w-0 flex-1 truncate text-left">{entry.name}</span>
              <ChevronRight aria-hidden="true" className="text-muted-foreground" />
            </Button>
          </li>
        ))}
        {here.isPending && (
          <li className="grid h-24 place-items-center">
            <LoaderCircle aria-hidden="true" className="size-5 animate-spin text-muted-foreground" />
          </li>
        )}
        {data && !data.folders.length && !data.closed && (
          <li className="px-3 py-3 text-muted-foreground">{t("add.fold.none")}</li>
        )}
        {(data?.closed || here.isError) && (
          <li role="alert" className="px-3 py-3">
            {data?.closed || t("add.fold.failed")}
          </li>
        )}
      </ul>
      <p role="status" className="min-h-5 px-1 text-xs text-muted-foreground">
        {failed || (at && data && !data.closed ? counted : "")}
      </p>
      {at && data && !data.closed && (
        <>
          <LookOrChange legend={t("folders.may", { name })} change={change} onChoose={setChange} />
          {data.history && <p className="px-1 text-xs">{t("folders.history", { name })}</p>}
          <p className="px-1 text-xs text-muted-foreground">{t("folders.until", { name })}</p>
        </>
      )}
      <PaneActions align="end" words="all">
        <PaneAction icon={X} onClick={onClose}>
          {t("add.fold.cancel")}
        </PaneAction>
        <PaneAction
          icon={Check}
          primary
          disabled={
            !at || !data || here.isPlaceholderData || Boolean(data.closed) || (data.files === 0 && !change) || busy
          }
          onClick={() => {
            if (!data) return;
            setBusy(true);
            takeFolder(sessionId, data.path, change)
              .then(
                () => {
                  void client.invalidateQueries({ queryKey: keys.heinzel.givenFolders(sessionId) });
                  tellOtherWindows([sessionId]);
                  onClose();
                },
                (reason: unknown) => setFailed(reason instanceof ApiError ? reason.message : t("add.fold.failed")),
              )
              .finally(() => setBusy(false));
          }}
        >
          {t("add.fold.use")}
        </PaneAction>
      </PaneActions>
    </Sheet>
  );
}
