// One thing, large: the photo, a page of a PDF, or the words of a text, as hz keeps it and as the Heinzel gets it.
import { type UseQueryOptions, useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, LoaderCircle } from "lucide-react";
import { type ReactNode, type RefObject, useState } from "react";
import type { SchemaFileView } from "@/api/client";
import { keys } from "@/api/keys";
import { PaneAction } from "@/components/PaneActions";
import { OF_A_FILE, Prose } from "@/components/Prose";
import { t } from "@/i18n";
import { sharedFile } from "@/notes/queries";
import { Sheet } from "./Sheet";
import { viewThing } from "./server";
import { about } from "./size";
import { pictureOf } from "./things";
import type { Thing } from "./types";

/** The head of a Markdown file, its facts between two lines of dashes, as the code it is: else they run together. */
const withHead = (text: string) => text.replace(/^---\r?\n([\s\S]*?)\r?\n---[ \t]*(?=\r?\n|$)/, "~~~~yaml\n$1\n~~~~\n");

/** A page of a file, asked once and kept a little while. */
const KEPT = { staleTime: Number.POSITIVE_INFINITY, gcTime: 60_000, retry: false } as const;
const ofChat = (sessionId: string, thing: Thing, page: number): UseQueryOptions<SchemaFileView> => ({
  queryKey: keys.heinzel.thingView(sessionId, thing.id, page, "large"),
  queryFn: () => viewThing(sessionId, thing.id, page, true),
  ...KEPT,
});
type SharedFile = {
  /** One of the shared files, as a note links it (@/notes/NoteFiles). */
  shared: { path: string; changed: string; line: string };
  thing: Pick<Thing, "id" | "name"> & Partial<Pick<Thing, "pages" | "width" | "height">>;
};
type BigViewProps = {
  opener: RefObject<HTMLElement | null>;
  onClose: () => void;
  /** What can be done with it, below it. */
  children?: ReactNode;
} & ({ sessionId: string; thing: Thing; shared?: undefined } | SharedFile);

export default function BigView(props: BigViewProps) {
  const { thing, shared, opener, onClose, children } = props;
  const [page, setPage] = useState(1);
  const view = useQuery(
    props.shared
      ? sharedFile(props.shared.path, props.shared.changed, page, "large")
      : ofChat(props.sessionId, props.thing, page),
  );
  const small = page === 1 ? pictureOf(thing.id) : "";
  const pages = view.data?.pages ?? thing.pages ?? 1;
  const shown = view.data?.picture ? `data:image/jpeg;base64,${view.data.picture}` : small;
  const [width, height] = [view.data?.width ?? thing.width, view.data?.height ?? thing.height];
  return (
    <Sheet
      title={thing.name}
      line={props.shared ? props.shared.line : about(props.thing)}
      opener={opener}
      wide
      onClose={onClose}
    >
      <div className="grid min-h-40 min-w-0 flex-1 place-items-center overflow-auto rounded-lg">
        {shown ? (
          <img
            src={shown}
            alt={thing.name}
            // The small one stands in at the size of the large one, so that nothing jumps when that comes.
            width={width ?? undefined}
            height={height ?? undefined}
            className="h-auto max-h-[calc(var(--hz-viewport-height,100dvh)-9rem)] w-auto max-w-full rounded-lg object-contain"
          />
        ) : view.data?.text && /\.(?:md|markdown)$/i.test(thing.name) ? (
          <Prose state="cut" drawn={OF_A_FILE} className="w-full self-start p-2">
            {withHead(view.data.text)}
          </Prose>
        ) : view.data?.text ? (
          <pre className="w-full self-start whitespace-pre-wrap break-words p-2 font-sans">{view.data.text}</pre>
        ) : view.isPending ? (
          <LoaderCircle aria-hidden="true" className="size-6 animate-spin text-muted-foreground" />
        ) : (
          // A note's file is still there; then only its kind is one hz can't show, and hz says which.
          <p role="alert" className="max-w-prose p-2">
            {!shared ? t("add.view.gone") : view.isError ? view.error.message : t("note.file.empty")}
          </p>
        )}
      </div>
      {pages > 1 && (
        <div data-view-controls="" className="flex shrink-0 items-center justify-center gap-2">
          <PaneAction ghost icon={ChevronLeft} disabled={page <= 1} onClick={() => setPage(page - 1)}>
            {t("add.view.back")}
          </PaneAction>
          <p role="status" className="min-w-28 text-center text-xs">
            {t("add.view.page", { page, pages })}
          </p>
          <PaneAction ghost icon={ChevronRight} disabled={page >= pages} onClick={() => setPage(page + 1)}>
            {t("add.view.next")}
          </PaneAction>
        </div>
      )}
      {children}
    </Sheet>
  );
}
