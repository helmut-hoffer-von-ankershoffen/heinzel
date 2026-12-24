// What became of the suggestions sent from this computer (`?panel=suggestions`): how each one stands in the tracker
// now, and a way to it. The notice that says one is done leads here.
import { Bug, CircleCheck, CircleDashed, ExternalLink, Lightbulb, MousePointerClick, X } from "lucide-react";
import { useId, useRef } from "react";
import { createPortal } from "react-dom";
import { useSuggestions } from "@/api/queries";
import type { components } from "@/api/schema";
import { Loaded } from "@/components/common";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";
import { wayTo } from "./way";

type Followed = components["schemas"]["Followed"];

/** How it stands, in the tracker's own words until it is done: "in_progress" reads "In progress". */
export function standing(item: Followed): string {
  if (item.done_at)
    return item.released_in ? t("point.list.released", { version: item.released_in }) : t("point.list.done");
  const words = item.state.replace(/[_\s]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : t("point.list.open");
}

const day = (at: string) => new Date(at).toLocaleDateString([], { day: "numeric", month: "short" });

export default function Suggestions({ onClose, onStart }: Readonly<{ onClose: () => void; onStart: () => void }>) {
  const titleId = useId();
  const box = useRef<HTMLDivElement>(null);
  const list = useSuggestions();
  usePaneFocus({ open: true, pane: box, onClose });
  return createPortal(
    // biome-ignore lint/a11y/noStaticElementInteractions: a click on the backdrop closes it; Escape and the close button do for keyboards
    <div
      className="viewport-overlay fixed z-(--layer-modal) flex items-center justify-center bg-black/50 p-4 max-sm:items-end max-sm:p-0"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="flex max-h-full w-[min(36rem,100%)] flex-col overflow-hidden rounded-xl border border-border bg-popover shadow-2xl"
      >
        <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border pr-2 pl-4">
          <h2 id={titleId} className="min-w-0 truncate text-ui font-medium">
            {t("point.list")}
          </h2>
          <div data-pane-chrome="" className="ml-auto">
            <PaneAction ghost icon={X} onClick={onClose} autoFocus>
              {t("point.dismiss")}
            </PaneAction>
          </div>
        </header>
        <div className="min-h-24 flex-1 overflow-y-auto p-2">
          <Loaded query={list}>
            {({ suggestions, problem }) => (
              <>
                {problem && (
                  <p role="status" className="px-2 pt-1 pb-2 text-sm text-muted-foreground">
                    {t("point.list.before", { problem })}
                  </p>
                )}
                {suggestions.length === 0 && (
                  <p className="px-2 py-6 text-center text-sm text-muted-foreground">{t("point.list.empty")}</p>
                )}
                <ul className="flex flex-col">
                  {suggestions.map((item) => (
                    <Row key={`${item.key} ${item.sent_at}`} item={item} />
                  ))}
                </ul>
              </>
            )}
          </Loaded>
        </div>
        <PaneActions words="all" align="end" className="mt-0 shrink-0 px-3 py-3">
          <PaneAction key="start" icon={MousePointerClick} onClick={onStart}>
            {t("point.start")}
          </PaneAction>
        </PaneActions>
      </div>
    </div>,
    document.body,
  );
}

function Row({ item }: Readonly<{ item: Followed }>) {
  const Icon = item.done_at ? CircleCheck : CircleDashed;
  const Kind = item.kind === "bug" ? Bug : Lightbulb;
  const way = wayTo(item.url);
  return (
    <li className="flex min-w-0 items-start gap-3 rounded-lg px-2 py-2">
      <Icon aria-hidden className={cn("mt-0.5 size-5 shrink-0", item.done_at ? "text-ok" : "text-muted-foreground")} />
      <div className="min-w-0 flex-1">
        <p className="break-words text-ui">{item.title}</p>
        <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground">
          <span className={cn("font-medium", item.done_at ? "text-ok" : "text-foreground/90")}>{standing(item)}</span>
          <span className="inline-flex items-center gap-1">
            <Kind aria-hidden className="size-3.5" />
            {t(`point.${item.kind}`)}
          </span>
          <span>{t("point.list.sent", { day: day(item.sent_at) })}</span>
        </p>
      </div>
      {way && (
        <PaneAction ghost icon={ExternalLink} className="shrink-0 pointer-coarse:size-11" {...way}>
          {t("point.open", { key: item.key })}
        </PaneAction>
      )}
    </li>
  );
}
