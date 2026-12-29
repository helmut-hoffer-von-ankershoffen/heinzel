// A Heinzel's jobs as the API gives them (`hz heinzel jobs`), and every press on them. One read per Heinzel: the chat,
// its page and Today share it, so a question answered in one place is gone in the others.
import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { ApiError, api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { takeIn } from "@/api/overlay";
import { heinzelChanged } from "@/heinzel/changed";
import type { Example } from "@/heinzel/examples";
import { takeSnapshot } from "@/heinzel/news";
import { comesSoon, useOwnSchedule } from "@/heinzel/own/queries";
import { tookNews } from "@/heinzel/press";
import { HEARTBEAT } from "@/lib/refreshFeedback";
import { holds, reading } from "./access";
import { forgetPress } from "./lostPress";
import type { Access, Answered, HeinzelAsk, HeinzelJob, HeinzelJobs, JobRun, JobView } from "./types";

const WORKING_MS = 2_000;
const RESTING_MS = 20_000;

const running = (jobs: HeinzelJobs | undefined) => jobs?.jobs.some((view) => view.last_run?.outcome === "running");

/** Whether one runs, or comes within the next minute: then its answer stands in the open chat at once. */
const busy = (jobs: HeinzelJobs | undefined) =>
  running(jobs) || jobs?.jobs.some(({ state, next_run }) => state === "on" && comesSoon(next_run));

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
    refetchInterval: ({ state }) => (state.error ? false : busy(state.data) ? WORKING_MS : RESTING_MS),
  });

/** The calendars hz reads by name, and those that are switched off; asked only while a card speaks of them. */
export const useCalendars = (enabled: boolean) =>
  useQuery({ queryKey: keys.org.calendars, queryFn: () => unwrap(api.GET("/org/calendars")), retry: false, enabled });

/** An open chat reads itself again when a run begins or ends: its line and its report stand there, whoever began it. */
export function useChatFollowsRuns(sessionId: string) {
  const client = useQueryClient();
  const runs = useHeinzelJobs(sessionId).data?.jobs.map((view) => [view.last_run?.run_id, view.last_run?.outcome]);
  // What it wakes itself for, and what a message of another Heinzel woke it for, is no run of a job.
  const own = useOwnSchedule(sessionId).data?.last_run;
  const now = runs && JSON.stringify([runs, own]);
  const before = useRef(now);
  useEffect(() => {
    if (now === undefined || now === before.current) return;
    if (before.current !== undefined) void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
    before.current = now;
  }, [client, sessionId, now]);
}

/** What stands after a press: hz's answer at once, then everything that shows them. */
async function settle(client: QueryClient, sessionId: string, jobs?: HeinzelJobs) {
  if (!jobs) return heinzelChanged(client, [sessionId]);
  const key = keys.heinzel.jobs(sessionId);
  await takeIn(client, key, jobs);
  void heinzelChanged(client, [sessionId], [key]);
}

/** hz took it not: what was on the screen is old, whatever news have come, so this is there anew before the next press. */
async function settleRefused(client: QueryClient, sessionId: string) {
  void heinzelChanged(client, [sessionId]);
  await client.refetchQueries({ queryKey: keys.heinzel.jobs(sessionId), exact: true });
}

/** One press on a question: it names the exact text that was on the screen. A yes to a new Heinzel says which it is. */
export function useAnswerAsk(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (press: { ask_id: string; digest: string; yes: boolean }): Promise<Answered> =>
      mine(sessionId, await unwrap(api.POST("/heinzel/answer-ask", { body: { session_id: sessionId, ...press } }))),
    // Whom it changed or made stands there whole, before the card says what came of it.
    onSuccess: async (jobs) => {
      const key = keys.heinzel.jobs(sessionId);
      const ids = [sessionId, jobs.changed?.session_id, jobs.created].filter((id) => typeof id === "string");
      void tookNews(client, jobs.news, ids, [key]);
      await takeIn(client, key, jobs);
      forgetPress(sessionId);
    },
    // The question may have changed or gone: the card shows what stands now before anything is pressed again.
    onError: (error) => {
      if (error instanceof ApiError) forgetPress(sessionId);
      return settleRefused(client, sessionId);
    },
  });
}

export function useSetRole(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    /** `saw`: the words these were written over; when they are others by now, hz refuses and says both. */
    mutationFn: async (words: { role: string; saw: string }): Promise<HeinzelJobs> =>
      mine(sessionId, await unwrap(api.POST("/heinzel/set-role", { body: { session_id: sessionId, ...words } }))),
    onSuccess: (jobs) => settle(client, sessionId, jobs),
    onError: () => settleRefused(client, sessionId),
  });
}

/** The writing of a job that somebody saw when they began to change it. It moves on with their own saves. */
export type Seen = { current: Pick<JobView, "job" | "saved"> };

/** What it runs on is said only when somebody chose it: without a word of it hz leaves that as it is. */
async function putJob(sessionId: string, job: HeinzelJob, saw = 0, chose = false): Promise<HeinzelJobs> {
  const { job_id, title, task, when, tell, today, with_sound, thinking, runs_on, skill } = job;
  const { times, days, every_minutes, first, last, of_month, not_after } = when;
  const often = every_minutes === null ? { at: times } : { every_minutes };
  const body = {
    session_id: sessionId,
    job_id,
    title,
    task,
    tell,
    today,
    with_sound,
    thinking,
    skill: skill ?? "",
    days,
    first: first ?? "",
    last: last ?? "",
    of_month: of_month?.length ? of_month : ["none"],
    not_after: not_after ?? "",
    ...often,
    ...(chose && { model: runs_on?.model ?? "", effort: runs_on?.effort ?? null }),
    saw,
  };
  return mine(sessionId, await unwrap(api.POST("/heinzel/save-job", { body })));
}

/** Its first job, at one press; the answer is that job's id. Pressed again after a lost answer, it is not there twice. */
export async function beginWith(client: QueryClient, sessionId: string, { job, reads }: Example): Promise<string> {
  const own = ({ jobs }: HeinzelJobs) =>
    jobs.find((view) => view.job.title === job.title && view.job.task === job.task);
  const before = own(await client.fetchQuery({ ...readJobs(sessionId), staleTime: 0 }));
  if (before) return before.job.job_id;
  const now = await putJob(sessionId, job);
  await settle(client, sessionId, now);
  const may = reads && reading(reads);
  if (may && !holds(now.access, may)) {
    const access = { may: [...now.access.may, may] };
    // Without an answer the job stands all the same, and asks when it first needs it.
    await api.POST("/heinzel/ask-access", { body: { session_id: sessionId, access } }).catch(() => null);
    await settle(client, sessionId);
  }
  return own(now)?.job.job_id ?? "";
}

/**
 * A new or changed job; it counts at once. One after the other, so that the last thing typed is what stands. hz takes
 * only what differs from the writing that was `seen`; what somebody else changed in the meantime stays. Without one it
 * is a new job.
 */
export function useSaveJob(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    scope: { id: `heinzel-job-${sessionId}` },
    mutationFn: async ({
      words,
      seen,
    }: { words: Partial<HeinzelJob>; seen: Seen } | { words: HeinzelJob; seen?: undefined }): Promise<HeinzelJobs> => {
      const job = { ...seen?.current.job, ...words } as HeinzelJob;
      const now = await putJob(sessionId, job, seen?.current.saved, "runs_on" in words && (!!seen || !!job.runs_on));
      const own = now.jobs.find((view) => view.job.job_id === job.job_id);
      if (seen && own) seen.current = own;
      return now;
    },
    onSuccess: (jobs) => settle(client, sessionId, jobs),
    // Somebody else may have changed it: what stands now comes beside what was typed.
    onError: () => settleRefused(client, sessionId),
  });
}

/** Ask for more access: a card with what is new, and nothing of it counts before the press there. */
/** Stop the run that goes on, as in the chat: its command ends within a second or two, and the job's row says so. */
export function useStopRun(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (run_id: string) =>
      unwrap(api.POST("/heinzel/stop-chat-turn", { body: { session_id: sessionId, request_id: run_id } })),
    onSettled: () => settle(client, sessionId),
  });
}

export function useAskAccess(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (access: Access): Promise<HeinzelAsk> =>
      mine(sessionId, await unwrap(api.POST("/heinzel/ask-access", { body: { session_id: sessionId, access } }))),
    onSuccess: () => settle(client, sessionId),
  });
}

/**
 * Take one thing back, with the one press on it. hz keeps what a Heinzel may use as one text with a yes: the shorter
 * one is asked for and answered in the same press, and only while it is really shorter than what holds now.
 */
export function useTakeBack(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (left: Access): Promise<HeinzelJobs> => {
      if (left.may.length === 0)
        return mine(sessionId, await unwrap(api.POST("/heinzel/take-access", { body: { session_id: sessionId } })));
      const ask: HeinzelAsk = mine(
        sessionId,
        await unwrap(api.POST("/heinzel/ask-access", { body: { session_id: sessionId, access: left } })),
      );
      if (!ask.access?.may.every((one) => holds(left, one) && holds(ask.has, one)))
        throw new Error("This would give more than it takes back.");
      const body = { session_id: sessionId, ask_id: ask.ask_id, digest: ask.digest, yes: true };
      return mine(sessionId, await unwrap(api.POST("/heinzel/answer-ask", { body })));
    },
    onSuccess: (jobs) => settle(client, sessionId, jobs),
    onError: () => settleRefused(client, sessionId),
  });
}

/** How much its jobs may use in a day (an amount, or `none`), or that they go on today although they have used it. */
export function useDayLimit(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (wish: "go-on" | { usd: string }): Promise<HeinzelJobs> => {
      if (wish === "go-on")
        return mine(sessionId, await unwrap(api.POST("/heinzel/go-on", { body: { session_id: sessionId } })));
      const body = { session_id: sessionId, usd: wish.usd };
      return mine(sessionId, await unwrap(api.POST("/heinzel/limit-jobs", { body })));
    },
    onSuccess: (jobs) => settle(client, sessionId, jobs),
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
    onError: () => settleRefused(client, sessionId),
  });
}

/** `chat`: the chat of another Heinzel that shows this one, and says after the press how it stands. */
function useComeOrGo(path: "/heinzel/restore" | "/heinzel/retire", sessionId: string, chat?: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST(path, { body: { session_id: sessionId, request_id: crypto.randomUUID() } })),
    onSuccess: (now) => {
      takeSnapshot(client, now);
      return heinzelChanged(client, chat ? [sessionId, chat] : [sessionId]);
    },
  });
}

/** Undo of retiring: it is there again, and its jobs wait until the person starts them. */
export const useBringBack = (sessionId: string, chat?: string) => useComeOrGo("/heinzel/restore", sessionId, chat);
/** Undo of a new one: it leaves the list and never wakes; all it did stays. */
export const useRetire = (sessionId: string, chat?: string) => useComeOrGo("/heinzel/retire", sessionId, chat);

/** *Try it now*: hz answers as the run begins; the job's row and the chat follow it. */
export function useTryJob(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (job_id: string): Promise<JobRun> =>
      (await unwrap(api.POST("/heinzel/run-job-now", { body: { session_id: sessionId, job_id } }))) as JobRun,
    onSettled: () => settle(client, sessionId),
  });
}

/** The latest runs of a job, newest first; read again until none works, for the list of jobs may hear of the end first. */
export const useJobRuns = (sessionId: string, jobId: string, working: boolean) =>
  useQuery({
    queryKey: keys.heinzel.jobRuns.job(sessionId, jobId),
    queryFn: async (): Promise<JobRun[]> =>
      (await unwrap(
        api.GET("/heinzel/job-runs", { params: { query: { session_id: sessionId, job_id: jobId, limit: 10 } } }),
      )) as JobRun[],
    retry: false,
    refetchInterval: ({ state }) =>
      working || state.data?.some((run) => run.outcome === "running") ? WORKING_MS : false,
    meta: HEARTBEAT,
  });

/** One run with its report. */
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
