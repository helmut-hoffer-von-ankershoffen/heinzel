// The list above the message box while an "@" is written: it filters with each letter, and the field keeps the cursor.
// Loads with the first "@".
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { type RefObject, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import { api, type SchemaPointRow, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { AnchoredPopover } from "@/components/AnchoredPopover";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { PointSign } from "./SignText";

export type ListKeys = {
  /** What a key of the field does in here; false when it is not for the list. */
  press: (key: string) => boolean;
};
const AGAIN_MS = 300;
/** hz still goes through a folder: so many times it is asked again. */
const AGAIN_MOST = 10;

export default function AtList({
  sessionId,
  words,
  id,
  field,
  hands,
  onChoose,
  onClose,
  onActive,
}: {
  sessionId: string;
  words: string;
  /** Of the list; the rows are called `ID-0` and so on. */
  id: string;
  field: RefObject<HTMLTextAreaElement | null>;
  hands: RefObject<ListKeys | null>;
  onChoose: (row: SchemaPointRow) => void;
  onClose: () => void;
  /** The row the arrow keys are on, for a screen reader; null when there is none. */
  onActive: (row: string | null) => void;
}) {
  const asked = useRef(0);
  // biome-ignore lint/correctness/useExhaustiveDependencies: other words are another question
  useEffect(() => {
    asked.current = 0;
  }, [words]);
  const { data, isPlaceholderData } = useQuery({
    queryKey: keys.heinzel.pointList(sessionId, words),
    queryFn: () => {
      asked.current += 1;
      return unwrap(api.GET("/heinzel/point-list", { params: { query: { session_id: sessionId, words } } }));
    },
    placeholderData: keepPreviousData,
    staleTime: 1000,
    gcTime: 10_000,
    retry: false,
    refetchInterval: (query) => (query.state.data?.more && asked.current < AGAIN_MOST ? AGAIN_MS : false),
  });
  const rows = data?.rows ?? [];
  const [active, setActive] = useState<{ words: string; at: number }>({ words, at: 0 });
  const at = active.words === words ? Math.min(active.at, Math.max(0, rows.length - 1)) : 0;
  const shown = rows.length > 0;
  // Enter came faster than the rows for these letters: the first of them is chosen as soon as they are there.
  const [soon, setSoon] = useState(false);
  const settled = data !== undefined && !isPlaceholderData;
  useEffect(() => {
    if (!soon || !settled) return;
    setSoon(false);
    if (rows[0]) onChoose(rows[0]);
  }, [soon, settled, rows, onChoose]);
  useImperativeHandle(hands, () => ({
    press: (key) => {
      if (key === "Enter" || key === "Tab") {
        if (!settled) setSoon(true);
        else if (rows[at]) onChoose(rows[at]);
        else return false;
        return true;
      }
      if ((key !== "ArrowDown" && key !== "ArrowUp") || !shown) return false;
      setActive({ words, at: (at + (key === "ArrowDown" ? 1 : -1) + rows.length) % rows.length });
      return true;
    },
  }));
  useLayoutEffect(() => {
    onActive(shown ? `${id}-${at}` : null);
    document.getElementById(`${id}-${at}`)?.scrollIntoView?.({ block: "nearest" });
  }, [shown, at, id, onActive]);
  if (!shown) {
    // Words with a blank in them that nothing fits are a sentence that goes on.
    if (!settled || /\s/.test(words)) return null;
    return (
      <AnchoredPopover anchor={field} side="above" align="start" into="none" className="w-72" onClose={onClose}>
        <p role="status" className="px-3 py-2 text-muted-foreground text-sm">
          {t("at.none")}
        </p>
      </AnchoredPopover>
    );
  }
  return (
    <AnchoredPopover
      anchor={field}
      side="above"
      align="start"
      into="none"
      className="max-h-80! w-[min(26rem,calc(100vw-1rem))]"
      onClose={onClose}
      // A press in the list leaves the cursor in the field, and an iPhone its keyboard.
      onMouseDown={(event) => event.preventDefault()}
    >
      <div id={id} role="listbox" aria-label={t("at.list")}>
        {rows.map((row, number) => (
          // The field keeps the focus and names the row it is on (aria-activedescendant).
          <Button
            type="button"
            variant="ghost"
            tabIndex={-1}
            key={row.ref}
            id={`${id}-${number}`}
            role="option"
            aria-selected={number === at}
            title={row.where ? `${row.where} / ${row.name}` : row.name}
            className={cn(
              "flex h-auto min-h-9 w-full cursor-default justify-start gap-3 py-1 text-left font-normal transition-none hover:bg-transparent [&_svg]:size-4.5 pointer-coarse:min-h-11",
              number === at && "bg-accent text-accent-foreground hover:bg-accent",
            )}
            onPointerMove={() => number !== at && setActive({ words, at: number })}
            onClick={() => onChoose(row)}
          >
            <PointSign kind={row.kind} className="size-4.5 shrink-0 text-icon" />
            <span className="min-w-0 flex-1 truncate">{row.name}</span>
            <span className="max-w-[45%] shrink-0 truncate text-muted-foreground text-xs">
              {row.where || t(`at.kind.${row.kind}`)}
            </span>
          </Button>
        ))}
      </div>
      <p role="status" className="sr-only">
        {t("at.count", { count: rows.length })}
      </p>
    </AnchoredPopover>
  );
}
