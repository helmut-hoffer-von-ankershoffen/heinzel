// A job that saves itself: what a person changes stands on the screen at once and goes to hz a moment after the last
// letter, or when they leave the field. Only what they touched is theirs; the rest follows the job, which its Heinzel
// may change in the chat at the same time.
import { useCallback, useEffect, useRef, useState } from "react";
import { useSaveJob } from "./queries";
import type { HeinzelJob } from "./types";

/** How long after the last letter it is saved. */
export const TYPING_MS = 800;

type Draft = Partial<HeinzelJob>;
const same = (one: unknown, other: unknown) => JSON.stringify(one) === JSON.stringify(other);

export function useDraft(sessionId: string, job: HeinzelJob) {
  const save = useSaveJob(sessionId);
  const [draft, setDraft] = useState<Draft>({});
  const latest = useRef({ job, draft });
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const waiting = useRef(0);
  latest.current.job = job;
  const { mutate } = save;

  const put = useCallback((next: Draft) => {
    latest.current.draft = next;
    setDraft(next);
  }, []);

  const commit = useCallback(() => {
    clearTimeout(timer.current);
    timer.current = undefined;
    const sent = latest.current.draft;
    const next = { ...latest.current.job, ...sent };
    if (!next.task.trim()) return;
    // While another text is on its way, the one before is a change too.
    if (waiting.current === 0 && same(next, latest.current.job)) return put({});
    waiting.current += 1;
    mutate(next, {
      onSettled: () => {
        waiting.current -= 1;
      },
      // What was typed while it was saved is not in there: it stays, and its own moment comes.
      onSuccess: () => {
        const left = Object.entries(latest.current.draft).filter(
          ([key, value]) => !same(value, sent[key as keyof Draft]),
        );
        put(Object.fromEntries(left));
      },
    });
  }, [mutate, put]);

  const change = useCallback(
    (more: Draft, typing: boolean) => {
      put({ ...latest.current.draft, ...more });
      clearTimeout(timer.current);
      timer.current = setTimeout(commit, typing ? TYPING_MS : 0);
    },
    [commit, put],
  );

  // Leaving the page is no reason to lose the last words.
  const leave = useCallback(() => {
    if (timer.current !== undefined) commit();
  }, [commit]);
  useEffect(() => leave, [leave]);

  const shown = { ...job, ...draft };
  return {
    job: shown,
    change,
    leave,
    again: commit,
    missing: !shown.task.trim(),
    state: save.isPending
      ? ("saving" as const)
      : save.isError
        ? ("failed" as const)
        : save.isSuccess
          ? ("saved" as const)
          : null,
    error: save.error,
  };
}
