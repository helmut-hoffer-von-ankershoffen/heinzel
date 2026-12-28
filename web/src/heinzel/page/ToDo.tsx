// "To do": the list a Heinzel keeps for what it is at, ticked and added to by both. Without anything on it, it isn't here.
import { useId, useRef } from "react";
import { TodoList } from "@/heinzel/todo/TodoList";
import { useTodo } from "@/heinzel/todo/useTodo";
import { t } from "@/i18n";

export function ToDo({ sessionId, name }: { sessionId: string; name: string }) {
  const title = useId();
  const { items } = useTodo(sessionId);
  // Who takes the last one off may want to write another: then it stays for this visit.
  const had = useRef(false);
  had.current ||= (items?.length ?? 0) > 0;
  if (!had.current) return null;
  return (
    <section aria-labelledby={title} className="flex flex-col gap-3">
      <h2 id={title} className="text-base font-semibold">
        {t("page.todo", { name })}
      </h2>
      <TodoList sessionId={sessionId} name={name} />
    </section>
  );
}
