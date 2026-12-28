// "What NAME has to do": the list a Heinzel keeps for what it is at, ticked and added to by both. Without anything on
// it, it isn't here.
import { useRef } from "react";
import { TodoList } from "@/heinzel/todo/TodoList";
import { useTodo } from "@/heinzel/todo/useTodo";
import { t } from "@/i18n";
import { Block } from "../Block";

export function ToDo({ sessionId, name }: Readonly<{ sessionId: string; name: string }>) {
  const { items } = useTodo(sessionId);
  // Who takes the last one off may want to write another: then it stays for this visit.
  const had = useRef(false);
  had.current ||= (items?.length ?? 0) > 0;
  if (!had.current) return null;
  return (
    <Block title={t("page.todo", { name })}>
      <TodoList sessionId={sessionId} name={name} />
    </Block>
  );
}
