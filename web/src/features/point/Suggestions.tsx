// What became of the suggestions sent from this computer (`?panel=suggestions`): how each one stands in the tracker
// now, and a way to it. The notice that says one is done leads here. While nothing can be suggested it says what to
// choose instead of offering a start.
import {
  Bug,
  CircleCheck,
  CircleDashed,
  CircleMinus,
  ExternalLink,
  Lightbulb,
  MousePointerClick,
  Settings,
  X,
} from "lucide-react";
import { useId } from "react";
import { usePointAnswer, useSuggestions } from "@/api/queries";
import type { components } from "@/api/schema";
import { Loaded } from "@/components/common";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { Pane } from "./Pane";
import { wayTo } from "./way";

type Followed = components["schemas"]["Followed"];

/** What the usual words of trackers for an open issue mean for the one who sent it (the same as `STANDS` of the server). */
const STANDS = new Map<string, Parameters<typeof t>[0]>([
  ...["", "open", "new", "todo", "to do", "backlog"].map((word) => [word, "point.list.waits"] as const),
  ...["in progress", "started", "doing"].map((word) => [word, "point.list.works"] as const),
  ...["in review", "review"].map((word) => [word, "point.list.checks"] as const),
  ["blocked", "point.list.stuck"],
  ...["deferred", "on hold"].map((word) => [word, "point.list.later"] as const),
]);
const wordsOf = (item: Followed) => item.state.replace(/[_\s]+/g, " ").trim();

/** How it stands, in plain words; a word of the tracker's that is not in `STANDS` is shown as it is. */
export function standing(item: Followed): string {
  if (item.done)
    return item.released_in ? t("point.list.released", { version: item.released_in }) : t("point.list.done");
  const words = wordsOf(item);
  const plain = item.closed_at ? undefined : STANDS.get(words.toLowerCase());
  if (plain) return t(plain);
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : t("point.list.closed");
}

const day = (at: string) => new Date(at).toLocaleDateString([], { day: "numeric", month: "short" });

export default function Suggestions({ onClose, onStart }: Readonly<{ onClose: () => void; onStart: () => void }>) {
  const titleId = useId();
  const list = useSuggestions();
  const answer = usePointAnswer().data;
  const missing = answer?.ready === false ? answer : null;
  return (
    <Pane titleId={titleId} onClose={onClose} className="w-[min(36rem,100%)]">
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border pr-2 pl-4">
        <h2 id={titleId} className="min-w-0 truncate text-ui font-medium">
          {t("point.list")}
        </h2>
        <div data-pane-chrome="" className="ml-auto">
          <PaneAction ghost icon={X} onClick={onClose}>
            {t("point.dismiss")}
          </PaneAction>
        </div>
      </header>
      <div className="min-h-24 flex-1 overflow-y-auto p-2">
        <Loaded query={list}>
          {({ suggestions, problem }) => (
            <>
              {(problem || missing?.reason) && (
                <p role="status" className="px-2 pt-1 pb-2 text-sm text-muted-foreground">
                  {problem || missing?.reason}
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
        {missing ? (
          missing.settings && (
            <PaneAction key="settings" icon={Settings} to={`?settings=${missing.settings}`}>
              {missing.tracker ? t("point.setup", { tracker: missing.tracker }) : t("point.list.settings")}
            </PaneAction>
          )
        ) : (
          <PaneAction key="start" icon={MousePointerClick} onClick={onStart}>
            {t("point.start")}
          </PaneAction>
        )}
      </PaneActions>
    </Pane>
  );
}

function Row({ item }: Readonly<{ item: Followed }>) {
  const Icon = item.done ? CircleCheck : item.closed_at ? CircleMinus : CircleDashed;
  const Kind = item.kind === "bug" ? Bug : Lightbulb;
  const way = wayTo(item.url);
  return (
    <li className="flex min-w-0 items-start gap-3 rounded-lg px-2 py-2">
      <Icon aria-hidden className={cn("mt-0.5 size-5 shrink-0", item.done ? "text-ok" : "text-muted-foreground")} />
      <div className="min-w-0 flex-1">
        <p className="break-words text-ui">{item.title}</p>
        {item.outcome && <p className="mt-0.5 break-words text-sm">{item.outcome}</p>}
        <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground">
          <span className={cn("font-medium", item.done ? "text-ok" : "text-foreground/90")}>{standing(item)}</span>
          <span className="inline-flex items-center gap-1">
            <Kind aria-hidden className="size-3.5" />
            {t(`point.${item.kind}`)}
          </span>
          <span>{t("point.list.sent", { day: day(item.sent_at) })}</span>
          {item.unfollowed && <span>{t(`point.list.${item.unfollowed}`)}</span>}
        </p>
      </div>
      {way && (
        <PaneActions words="all" align="end" className="mt-0 shrink-0 border-t-0 p-0">
          <PaneAction key="open" icon={ExternalLink} {...way}>
            {t("point.list.open")}
          </PaneAction>
        </PaneActions>
      )}
    </li>
  );
}
