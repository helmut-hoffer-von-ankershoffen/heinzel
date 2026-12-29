// "What the tools did", from the chat's More menu: everything hz recorded about this chat's tools, turn by turn. Below
// an answer stands only its one line of steps; what belongs to no visible answer is found here.
import { X } from "lucide-react";
import { type ReactNode, useRef } from "react";
import type { components } from "@/api/schema";
import { ToolEvents } from "@/chat/ToolEvents";
import { PaneAction } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";

type ToolActivity = components["schemas"]["ToolActivity"];
type Snapshot = components["schemas"]["InputSnapshotView"];

/** The most entries hz hands out at once. */
export const TOOL_LOG_ALL = 100;
const WORDS = 48;

export function inputComparison(status: Snapshot["status"]): string {
  if (status === "first") return "first recorded result";
  return status === "unchanged"
    ? "same exact result as the previous read under this approval"
    : "different exact result from the previous read under this approval";
}

const opening = (text: string) => {
  const line = text.replace(/\s+/g, " ").trim();
  if (line.length <= WORDS) return line;
  return `${line.slice(0, WORDS).replace(/[\s.,;:]*\s\S*$/, "")}…`; // whole words
};

type Props = {
  /** What was recorded, oldest first. Null when it could not be read, undefined while it is being read. */
  items: ToolActivity[] | null | undefined;
  limit: number;
  onMore: () => void;
  reads: Snapshot[] | null | undefined;
  /** The answers on the page, by their turn. */
  answers: ReadonlyMap<string, string>;
  onClose: () => void;
};

function Recorded({ items, limit, onMore, answers }: Readonly<Pick<Props, "items" | "limit" | "onMore" | "answers">>) {
  if (items === undefined) return <p role="status">{t("state.loading")}</p>;
  if (items === null) return <p role="alert">{t("chat.toolLog.unavailable")}</p>;
  if (!items.length) return <p>{t("chat.toolLog.none")}</p>;
  const turns = [...new Set(items.map((item) => item.turn_id))].reverse();
  return (
    <>
      <p className="text-muted-foreground">{t("chat.toolLog.latest", { count: limit })}</p>
      {turns.map((turn) => {
        const answer = answers.get(turn);
        return (
          <ToolEvents
            key={turn}
            items={items.filter((item) => item.turn_id === turn)}
            label={answer ? t("chat.toolLog.answer", { text: opening(answer) }) : t("chat.toolLog.noAnswer")}
          />
        );
      })}
      {limit < TOOL_LOG_ALL && items.length >= limit && (
        <Button type="button" size="sm" variant="outline" className="min-h-11" onClick={onMore}>
          {t("chat.toolLog.more")}
        </Button>
      )}
      {limit >= TOOL_LOG_ALL && <p className="text-muted-foreground">{t("chat.toolLog.end", { count: limit })}</p>}
    </>
  );
}

function Reads({ reads, answers }: Readonly<Pick<Props, "reads" | "answers">>): ReactNode {
  if (reads === null) return <p role="alert">Input comparison history is unavailable.</p>;
  if (!reads?.length) return null;
  return (
    <section aria-label="Recent input comparisons" className="space-y-1 text-xs text-muted-foreground">
      <p>
        Showing up to 20 recent approved read comparisons. Exact results may omit source events; this is not event
        deduplication or complete history.
      </p>
      {reads
        .filter((item) => !answers.has(item.turn_id))
        .map((item) => (
          <p key={item.seq}>Read without a visible reply: {inputComparison(item.status)}.</p>
        ))}
    </section>
  );
}

export function ToolLog({ onClose, reads, answers, ...recorded }: Readonly<Props>) {
  const pane = useRef<HTMLElement>(null);
  usePaneFocus({ open: true, pane, onClose });
  return (
    <section
      ref={pane}
      aria-label={t("chat.toolLog")}
      // It covers the chat, so the keyboard never goes on behind it: Tab out closes it, as in the header's menus.
      onBlur={(event) => {
        if (event.relatedTarget && !pane.current?.contains(event.relatedTarget as Node)) onClose();
      }}
      className="absolute inset-0 z-20 flex flex-col bg-background outline-none"
    >
      <div className="chat-panel-header flex shrink-0 items-center justify-between border-b border-border pr-2 pl-3">
        <h3 className="font-medium">{t("chat.toolLog")}</h3>
        <PaneAction ghost icon={X} onClick={onClose}>
          {t("chat.toolLog.close")}
        </PaneAction>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3 text-sm">
        <Recorded {...recorded} answers={answers} />
        <Reads reads={reads} answers={answers} />
      </div>
    </section>
  );
}
