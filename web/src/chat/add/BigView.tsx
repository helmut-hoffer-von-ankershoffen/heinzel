// One thing, large: the photo, a page of a PDF, or the words of a text, as hz keeps it and as the Heinzel gets it.
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, LoaderCircle } from "lucide-react";
import { type RefObject, useState } from "react";
import { keys } from "@/api/keys";
import { PaneAction } from "@/components/PaneActions";
import { OF_A_FILE, Prose } from "@/components/Prose";
import { t } from "@/i18n";
import { Sheet } from "./Sheet";
import { viewThing } from "./server";
import { about } from "./size";
import { pictureOf } from "./things";
import type { Thing } from "./types";

/** The head of a Markdown file, its facts between two lines of dashes, as the code it is: else they run together. */
const withHead = (text: string) => text.replace(/^---\r?\n([\s\S]*?)\r?\n---[ \t]*(?=\r?\n|$)/, "~~~~yaml\n$1\n~~~~\n");

export default function BigView({
  sessionId,
  thing,
  opener,
  onClose,
}: {
  sessionId: string;
  thing: Thing;
  opener: RefObject<HTMLElement | null>;
  onClose: () => void;
}) {
  const [page, setPage] = useState(1);
  const view = useQuery({
    queryKey: keys.heinzel.thingView(sessionId, thing.id, page, "large"),
    queryFn: () => viewThing(sessionId, thing.id, page, true),
    staleTime: Number.POSITIVE_INFINITY,
    gcTime: 60_000,
    retry: false,
  });
  const small = page === 1 ? pictureOf(thing.id) : "";
  const pages = view.data?.pages ?? thing.pages ?? 1;
  const shown = view.data?.picture ? `data:image/jpeg;base64,${view.data.picture}` : small;
  const [width, height] = [view.data?.width ?? thing.width, view.data?.height ?? thing.height];
  return (
    <Sheet title={thing.name} line={about(thing)} opener={opener} wide onClose={onClose}>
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
          <p role="alert">{t("add.view.gone")}</p>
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
    </Sheet>
  );
}
