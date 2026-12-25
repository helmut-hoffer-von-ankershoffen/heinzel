// A Heinzel's jobs as the API gives them (`hz heinzel jobs`), and every press on them. One read per Heinzel: the chat,
// its page and Today share it, so a question answered in one place is gone in the others.
import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { HEARTBEAT } from "@/lib/refreshFeedback";
import type { Answered, HeinzelAsk, HeinzelJob, HeinzelJobs, JobRun, TakesOver } from "./types";

const WORKING_MS = 2_000;
const RESTING_MS = 20_000;

const running = (jobs: HeinzelJobs | undefined) => jobs?.jobs.some((view) => view.last_run?.outcome === "running");

/** The answer of this Heinzel, every field there. */
function mine<Full extends { session_id: string }>(sessionId: string, answer: { session_id: string }): Full {
  if (answer.session_id !== sessionId) throw new Error("These jobs belong to another Heinzel.");
  return answer as Full;
}

export const readJobs = (sessionId: string) => ({
  queryKey: keys.heinzel.jobs(sessionId),
  queryFn: async (): Promise<HeinzelJobs> =>
    mine(sessionId, await unwrap(api.GET("/heinzel/jobs", { params: { query: { session_id: sessionId } } }))),
  retry: false,
  meta: HEARTBEAT,
});

/** Its role, jobs and open questions, asked again while they stand on the screen: soon while a job works. */
export const useHeinzelJobs = (sessionId: string, enabled = true) =>
  useQuery({
    ...readJobs(sessionId),
    enabled,
    refetchInterval: ({ state }) => (state.error ? false : running(state.data) ? WORKING_MS : RESTING_MS),
  });

/** An open chat reads itself again when a run begins or ends: its line and its report stand there, whoever began it. */
export function useChatFollowsRuns(sessionId: string) {
  const client = useQueryClient();
  const runs = useHeinzelJobs(sessionId).data?.jobs.map((view) => [view.last_run?.run_id, view.last_run?.outcome]);
  const now = runs && JSON.stringify(runs);
  const before = useRef(now);
  useEffect(() => {
    if (now === undefined || now === before.current) return;
    if (before.current !== undefined) void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
    before.current = now;
  }, [client, sessionId, now]);
}

/** What stands after a press: hz's answer at once, then everything that counts questions or runs. */
function settle(client: QueryClient, sessionId: string, jobs?: HeinzelJobs) {
  if (jobs) client.setQueryData(keys.heinzel.jobs(sessionId), jobs);
  void client.invalidateQueries({ queryKey: keys.heinzel.sessions });
  void client.invalidateQueries({ queryKey: keys.heinzel.jobRuns.all(sessionId) });
  return jobs ? undefined : client.invalidateQueries({ queryKey: keys.heinzel.jobs(sessionId) });
}

/** One press on a question: it names the exact text that was on the screen. A yes to a new Heinzel says which it is. */
export function useAnswerAsk(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (press: { ask_id: string; digest: string; yes: boolean }): Promise<Answered> =>
      mine(sessionId, await unwrap(api.POST("/heinzel/answer-ask", { body: { session_id: sessionId, ...press } }))),
    onSuccess: (jobs) => settle(client, sessionId, jobs),
    // The question may have changed or gone: the card shows what stands now before anything is pressed again.
    onError: () => settle(client, sessionId),
  });
}

export function useSetRole(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (role: string): Promise<HeinzelJobs> =>
      mine(sessionId, await unwrap(api.POST("/heinzel/set-role", { body: { session_id: sessionId, role } }))),
    onSuccess: (jobs) => settle(client, sessionId, jobs),
  });
}

/** A new or changed job as a question; nothing of it runs before the yes. */
export function useAskJob(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (asked: { job: HeinzelJob; takes_over?: TakesOver | null }): Promise<HeinzelAsk> =>
      mine(
        sessionId,
        await unwrap(api.POST("/heinzel/ask-job", { body: { session_id: sessionId, why: "", ...asked } })),
      ),
    onSuccess: () => settle(client, sessionId),
  });
}

export type JobChange = "pause" | "resume" | "remove";
export function useChangeJob(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ job_id, change }: { job_id: string; change: JobChange }): Promise<HeinzelJobs> => {
      const body = { session_id: sessionId, job_id };
      switch (change) {
        case "pause":
          return mine(sessionId, await unwrap(api.POST("/heinzel/pause-job", { body })));
        case "resume":
          return mine(sessionId, await unwrap(api.POST("/heinzel/resume-job", { body })));
        case "remove":
          return mine(sessionId, await unwrap(api.POST("/heinzel/remove-job", { body })));
      }
    },
    onSuccess: (jobs) => settle(client, sessionId, jobs),
    onError: () => settle(client, sessionId),
  });
}

/** *Try it now*: hz answers as the run begins; the job's row and the chat follow it. */
export function useTryJob(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (job_id: string): Promise<JobRun> =>
      (await unwrap(api.POST("/heinzel/run-job-now", { body: { session_id: sessionId, job_id } }))) as JobRun,
    onSettled: () => {
      void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
      return settle(client, sessionId);
    },
  });
}

/** The latest runs of a job, newest first, without what the commands said. */
export const useJobRuns = (sessionId: string, jobId: string, working: boolean) =>
  useQuery({
    queryKey: keys.heinzel.jobRuns.job(sessionId, jobId),
    queryFn: async (): Promise<JobRun[]> =>
      (await unwrap(
        api.GET("/heinzel/job-runs", { params: { query: { session_id: sessionId, job_id: jobId, limit: 10 } } }),
      )) as JobRun[],
    retry: false,
    refetchInterval: working ? WORKING_MS : false,
    meta: HEARTBEAT,
  });

/** One run with everything its commands said. */
export const useJobRun = (sessionId: string, runId: string, enabled: boolean, working = false) =>
  useQuery({
    queryKey: keys.heinzel.jobRuns.run(sessionId, runId),
    queryFn: async (): Promise<JobRun> =>
      (await unwrap(
        api.GET("/heinzel/job-run", { params: { query: { session_id: sessionId, run_id: runId } } }),
      )) as JobRun,
    enabled,
    retry: false,
    refetchInterval: working ? WORKING_MS : false,
    meta: HEARTBEAT,
  });
