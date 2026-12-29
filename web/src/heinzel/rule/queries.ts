// The trigger of a task as the API gives it (`hz heinzel task-rule`), the one toggle, and a run right now (ADR 0264).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import type { Full, JobRun } from "@/heinzel/jobs/types";
import { HEARTBEAT } from "@/lib/refreshFeedback";

export type TaskRule = Full<components["schemas"]["TaskRule"]>;
export type RuleLine = TaskRule["lines"][number];
export type RulePart = NonNullable<RuleLine["part"]>;
export type Side = "schedule" | "trigger";

/** hz looks every half minute; so does an open rule. */
const LOOKS_MS = 30_000;

/** The rule with its values, read only while somebody has it open. */
export const useTaskRule = (sessionId: string, taskId: string) =>
  useQuery({
    queryKey: keys.heinzel.taskRules.one(sessionId, taskId),
    queryFn: async (): Promise<TaskRule> => {
      const rule = await unwrap(
        api.GET("/heinzel/task-rule", { params: { query: { session_id: sessionId, task_id: taskId } } }),
      );
      if (rule.session_id !== sessionId || rule.task_id !== taskId) throw new Error("This rule is another task's.");
      return rule as TaskRule;
    },
    retry: false,
    staleTime: 0,
    refetchInterval: ({ state }) => (state.error ? false : LOOKS_MS),
    meta: HEARTBEAT,
  });

/** All that says on what a task runs, read anew. */
function useReadAgain(sessionId: string) {
  const client = useQueryClient();
  return () =>
    Promise.all([
      client.invalidateQueries({ queryKey: keys.heinzel.jobs(sessionId) }),
      client.invalidateQueries({ queryKey: keys.heinzel.ownSchedule(sessionId) }),
      client.invalidateQueries({ queryKey: keys.heinzel.changes(sessionId) }),
      client.invalidateQueries({ queryKey: keys.heinzel.taskRules.all(sessionId) }),
    ]);
}

/** The toggle. One after the other with what is typed into the job, so that neither writes over the other. */
export function useRunsOn(sessionId: string, taskId: string) {
  const readAgain = useReadAgain(sessionId);
  return useMutation({
    scope: { id: `heinzel-job-${sessionId}` },
    mutationFn: (side: Side) =>
      unwrap(api.POST("/heinzel/task-runs-on", { body: { session_id: sessionId, task_id: taskId, side, rule: "" } })),
    onSettled: readAgain, // awaited: the toggle turns only when the times or the rule beside it stand there, too
  });
}

/** An entry of its own schedule, now; the answer comes when the run has ended. */
export function useRunEntry(sessionId: string) {
  const readAgain = useReadAgain(sessionId);
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (entry_id: string): Promise<JobRun> =>
      (await unwrap(api.POST("/heinzel/run-own-entry-now", { body: { session_id: sessionId, entry_id } }))) as JobRun,
    onSettled: () => {
      void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
      return readAgain();
    },
  });
}
