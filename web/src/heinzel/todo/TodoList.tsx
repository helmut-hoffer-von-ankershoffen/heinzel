// What a Heinzel has to do, as a list to tick, strike out and add to. Its page and its chat show the same one; the
// heading and the frame are theirs.
import { Plus, X } from "lucide-react";
import { useId, useRef, useState } from "react";
import { useUnsaved } from "@/chat/inside/unsaved";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { inOrder, type TodoItem, useTodo } from "./useTodo";

const LONGEST = 200;

/** How it stands with an item, in a few words; empty where the tick says it all. */
function standing({ state, why, waits_for, waits_on }: TodoItem): string {
  if (state === "waiting") return why ? t("todo.waitingWhy", { why }) : t("todo.waiting");
  if (state === "stuck") return why ? t("todo.stuckWhy", { why }) : t("todo.stuck");
  if (state === "done") return "";
  if (waits_on && (waits_for === "command" || waits_for === "message" || waits_for === "person"))
    return t(`todo.waitsFor.${waits_for}`, { on: waits_on });
  return state === "doing" ? t("todo.doing") : "";
}

export function TodoList({ sessionId, name }: Readonly<{ sessionId: string; name: string }>) {
  const { items, missing, failed, change } = useTodo(sessionId);
  const [words, setWords] = useState("");
  useUnsaved(words.trim() !== "");
  // What waited for the person stays at the top once it is ticked: no row moves away under a finger.
  const [stood, setStood] = useState<readonly string[]>([]);
  const field = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const label = useId();
  if (missing) return null;
  if (failed)
    return (
      <p role="alert" className="text-sm">
        {t("todo.unavailable")}
      </p>
    );
  if (!items) return null;
  const waits = items.filter(({ state, what }) => state === "waiting" && !stood.includes(what));
  if (waits.length > 0) setStood([...stood, ...waits.map(({ what }) => what)]);
  const shown = inOrder(items, stood);
  const asked = change.isPending ? change.variables : undefined;

  const strike = (what: string, index: number) =>
    change.mutate(
      { do: "strike", what },
      {
        // Its button is gone with it: the keyboard goes to the next one's, or to the field.
        onSuccess: () =>
          requestAnimationFrame(() => {
            if (document.activeElement !== document.body) return;
            const left = list.current?.querySelectorAll<HTMLElement>("[data-todo-strike]") ?? [];
            (left[Math.min(index, left.length - 1)] ?? field.current)?.focus();
          }),
      },
    );
  const add = () => {
    const what = words.trim();
    if (!what || change.isPending) return;
    change.mutate({ do: "add", what }, { onSuccess: () => setWords("") });
  };
  return (
    <div className="space-y-1">
      {shown.length > 0 && (
        <ul ref={list} aria-label={t("todo.label", { name })}>
          {shown.map((item, index) => {
            const { what, state } = item;
            const done = state === "done";
            const how = standing(item);
            return (
              <li key={what} data-todo={state} className="flex items-start gap-1">
                <label className="flex min-w-0 flex-1 cursor-pointer items-start gap-2.5 py-1.5 text-sm pointer-coarse:min-h-11 pointer-coarse:py-3">
                  <input
                    type="checkbox"
                    checked={asked?.what === what && asked.do !== "strike" ? asked.do === "tick" : done}
                    onChange={() => {
                      if (!change.isPending) change.mutate({ do: done ? "untick" : "tick", what });
                    }}
                    className="mt-0.5 size-4 shrink-0 accent-primary"
                  />
                  <span className="min-w-0 break-words">
                    <span className={cn(done && "text-muted-foreground line-through")}>{what}</span>
                    {how && (
                      <span
                        className={cn("block text-xs", state === "waiting" ? "font-medium" : "text-muted-foreground")}
                      >
                        {how}
                      </span>
                    )}
                  </span>
                </label>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  data-pane-action
                  data-todo-strike
                  aria-label={t("todo.strike", { what })}
                  title={t("todo.strikeTitle")}
                  onClick={() => !change.isPending && strike(what, index)}
                  className="shrink-0 pointer-coarse:size-11"
                >
                  <X aria-hidden />
                </Button>
              </li>
            );
          })}
        </ul>
      )}
      <form
        className="flex items-center gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          add();
        }}
      >
        <label htmlFor={label} className="sr-only">
          {t("todo.add", { name })}
        </label>
        <input
          ref={field}
          id={label}
          value={words}
          maxLength={LONGEST}
          autoComplete="off"
          placeholder={t("todo.placeholder")}
          onChange={(event) => setWords(event.target.value)}
          className="h-9 min-w-0 flex-1 rounded-lg border border-border bg-input px-3 text-ui pointer-coarse:h-11"
        />
        <Button type="submit" variant="ghost" data-pane-action disabled={!words.trim()} className="shrink-0">
          <Plus aria-hidden />
          {t("todo.addIt")}
        </Button>
      </form>
      {change.isError && (
        <p role="alert" className="text-sm">
          {t("todo.failed", { reason: reasonOf(change.error) })}
        </p>
      )}
    </div>
  );
}
