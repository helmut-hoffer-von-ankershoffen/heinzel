// What a Heinzel has to do (ADR 0206): read, ticked, added to and struck out, for its page and for its chat.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { useThere } from "@/api/there";
import { tellOtherWindows } from "@/heinzel/changed";
import { HEARTBEAT } from "@/lib/refreshFeedback";

type Listed = components["schemas"]["TodoItem"];
/** A later hz may have more states: `waiting` comes with the next one, and what isn't known is shown as open. */
export type TodoItem = Omit<Listed, "state"> & { state: Listed["state"] | "waiting" | (string & {}) };
export type TodoChange = { do: "add" | "tick" | "untick" | "strike"; what: string };

const WORKING_MS = 2_000;

/** `works`: the Heinzel is at it, so the list is read again and again. */
export function useTodo(sessionId: string, works = false) {
  const client = useQueryClient();
  const there = useThere(sessionId);
  const read = useQuery({
    queryKey: keys.heinzel.todo(sessionId),
    queryFn: () => unwrap(api.GET("/heinzel/todo", { params: { query: { session_id: sessionId } } })),
    enabled: !there,
    retry: false,
    refetchInterval: ({ state }) => (works && !state.error ? WORKING_MS : false),
    meta: HEARTBEAT,
  });
  const change = useMutation({
    mutationFn: (asked: TodoChange) =>
      unwrap(api.POST("/heinzel/todo-change", { body: { session_id: sessionId, ...asked } })),
    // One after the other: each answer is the whole list.
    scope: { id: `todo-${sessionId}` },
    onSuccess: async (now) => {
      // A read that began before the press must not bring back how it was.
      await client.cancelQueries({ queryKey: keys.heinzel.todo(sessionId) });
      client.setQueryData(keys.heinzel.todo(sessionId), now);
      tellOtherWindows([sessionId]);
    },
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.todo(sessionId) }),
  });
  return {
    items: read.data?.items as TodoItem[] | undefined,
    /** This hz has no such lists. */
    missing: read.error instanceof ApiError && read.error.status === 404,
    failed: read.isError && !read.data,
    change,
  };
}

/** What waits for the person comes first; else the order is the Heinzel's own. `stood`: what stood there already. */
export function inOrder(items: TodoItem[], stood: readonly string[] = []): TodoItem[] {
  const first = ({ state, what }: TodoItem) => state === "waiting" || stood.includes(what);
  return [...items.filter(first), ...items.filter((item) => !first(item))];
}
