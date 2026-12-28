// The checklist above the message box: one line, "2 of 5 done: Pack the books", that opens to the whole list.
import { useQueryClient } from "@tanstack/react-query";
import { ChevronRight, ListChecks } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { keys } from "@/api/keys";
import { NavRow } from "@/components/ui/nav-row";
import { TodoList } from "@/heinzel/todo/TodoList";
import { type TodoItem, useTodo } from "@/heinzel/todo/useTodo";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

/** What the person has to know first: what waits for them, else what it is doing, else what comes next. */
export function lineOf(items: TodoItem[]): string {
  const waits = items.find(({ state }) => state === "waiting");
  if (waits) return t("todo.line.waits", { what: waits.what });
  const done = items.filter(({ state }) => state === "done").length;
  const now = items.find(({ state }) => state === "doing") ?? items.find(({ state }) => state !== "done");
  const said = { done, count: items.length };
  return now ? t("todo.line.now", { ...said, what: now.what }) : t("todo.line.done", said);
}

export function TodoLine({
  sessionId,
  name,
  newest,
  answering,
}: Readonly<{ sessionId: string; name: string; newest: string; answering: boolean }>) {
  const client = useQueryClient();
  const { items } = useTodo(sessionId, answering);
  const [open, setOpen] = useState(false);
  const list = useId();
  // Each answer may have changed it.
  const seen = useRef(newest);
  useEffect(() => {
    if (seen.current === newest) return;
    seen.current = newest;
    void client.invalidateQueries({ queryKey: keys.heinzel.todo(sessionId) });
  }, [client, sessionId, newest]);
  // While it is open it stays, so that the field doesn't go when the last item is struck out.
  if (!items || (items.length === 0 && !open)) return null;
  return (
    // Where both don't fit, the list gets shorter, never the message box below it.
    <section
      aria-label={t("todo.label", { name })}
      className="flex min-h-0 shrink-[999] flex-col overflow-y-auto border-b border-border"
    >
      <NavRow
        aria-expanded={open}
        aria-controls={open ? list : undefined}
        onClick={() => setOpen(!open)}
        className="min-w-0 shrink-0 gap-2 rounded-none pl-3 text-muted-foreground pointer-fine:min-h-9"
      >
        <ListChecks aria-hidden className="size-3.5 shrink-0" />
        <span className="min-w-0 truncate">{lineOf(items)}</span>
        <ChevronRight aria-hidden className={cn("size-3.5 shrink-0 text-icon", open && "rotate-90")} />
      </NavRow>
      {open && (
        <div id={list} className="min-h-0 overflow-y-auto pr-1 pb-2 pl-3">
          <TodoList sessionId={sessionId} name={name} />
        </div>
      )}
    </section>
  );
}
