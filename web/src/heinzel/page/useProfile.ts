// A Heinzel's name and look, saved with the press that changes them: the page shows the new ones at once, and Undo puts
// back what stood before. One after the other, each over what hz answered to the one before, so quick presses never meet
// each other; a change made elsewhere meanwhile (the chat, the CLI) is refused by hz and shown, never written over.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, api, problem } from "@/api/client";
import { keys } from "@/api/keys";
import { inTurn, keepOwn, newestSeen } from "@/api/ownRevisions";
import type { components } from "@/api/schema";
import { registerReloadHold } from "@/features/runtime/updates/work";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import type { Look } from "@/heinzel/surprise";
import { t } from "@/i18n";

type Snapshot = components["schemas"]["SessionSnapshot"];
export type Profile = { name: string; appearance: Look };
/** What one press wants, and the revision that was on the screen then. */
type Press = { wanted: Profile; seen: number };
/** Why the last press was not saved, and the revision of the look these words stand beside. */
type Failure = { words: string; elsewhere: boolean; revision: number };

const DEFAULT_LOOK: Look = { age: "grown", build: "regular" };
export const sameProfile = (a: Profile, b: Profile) =>
  a.name === b.name && JSON.stringify(a.appearance) === JSON.stringify(b.appearance);
export const profileOf = ({ name, appearance }: Snapshot): Profile => ({
  name,
  appearance: appearance ?? DEFAULT_LOOK,
});

const changedElsewhere = (error: unknown) => error instanceof ApiError && error.code === "profile_changed";
function whyNot(error: unknown): string {
  if (changedElsewhere(error)) return t("page.saveElsewhere");
  // hz's words for a body it can't read are for programmers.
  if (error instanceof ApiError && error.status === 422) return t("page.saveUnread");
  return t("jobs.save.failed", { reason: reasonOf(error) });
}

/** Presses hz has not answered yet, of any page: they are in this window alone, so it asks before it closes. */
let unanswered = 0;
const stay = (event: BeforeUnloadEvent) => event.preventDefault();
function count(by: 1 | -1) {
  unanswered += by;
  if (unanswered > 0) window.addEventListener("beforeunload", stay);
  else window.removeEventListener("beforeunload", stay);
}
registerReloadHold(() => unanswered > 0);

export function useProfile(snapshot: Snapshot) {
  const { session_id: sessionId, profile_revision: revision } = snapshot;
  const client = useQueryClient();
  const saved = profileOf(snapshot);
  /** The newest press, until hz has answered it. */
  const [open, setOpen] = useState<Press | null>(null);
  const [earlier, setEarlier] = useState<Profile[]>([]);
  const [undone, setUndone] = useState(false);
  const [failure, setFailure] = useState<Failure | null>(null);
  const save = useMutation({
    scope: inTurn(sessionId),
    networkMode: "always", // hz is on this computer: it saves without the net, too
    mutationFn: async ({ wanted: { name, appearance }, seen }: Press) => {
      const body = {
        session_id: sessionId,
        request_id: crypto.randomUUID(),
        name: name.trim(),
        appearance,
        expected_revision: newestSeen(client, sessionId, seen),
      };
      const ask = () => api.POST("/heinzel/profile", { body });
      // No answer may be a lost one: hz counts the same request once, however often it comes.
      const { data, error, response } = await ask().catch(ask);
      if (!response.ok || !data) throw problem(response.status, error);
      if (data.session_id !== sessionId) throw new Error("Invalid profile acknowledgement");
      keepOwn(client, sessionId, data.profile_revision);
      return data;
    },
    onSuccess: (data, sent) => {
      client.setQueryData(keys.heinzel.session(sessionId), data);
      // A read that began before the save would bring the old look back: it is asked anew.
      if (client.isFetching({ queryKey: keys.heinzel.session(sessionId), exact: true }))
        void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId), exact: true });
      setOpen((now) => (now === sent ? null : now)); // a newer press is still on its way
      setFailure(null);
      void client.invalidateQueries({ queryKey: keys.heinzel.sessions });
    },
    onError: (error, sent) => {
      const elsewhere = changedElsewhere(error);
      const now = client.getQueryData<Snapshot>(keys.heinzel.session(sessionId))?.profile_revision ?? sent.seen;
      const over = newestSeen(client, sessionId, sent.seen);
      setFailure({ words: whyNot(error), elsewhere, revision: elsewhere ? over : now });
      setOpen((now) => (now === sent ? null : now));
      setEarlier([]);
      void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
    },
    onSettled: () => count(-1), // also when its page is gone by then
  });
  // The words go when a newer look is there. "This is how it is now" is said of the look somebody else gave it, which
  // comes only after these words: they stay with that one and go with the next.
  if (failure && revision > failure.revision)
    setFailure(failure.elsewhere ? { ...failure, elsewhere: false, revision } : null);
  const shown = open?.wanted ?? saved;
  const put = (wanted: Profile) => {
    const press = { wanted, seen: revision };
    setOpen(press);
    count(1);
    save.mutate(press);
  };
  return {
    shown,
    change: (next: Profile) => {
      if (sameProfile(next, shown)) return;
      setEarlier((steps) => [...steps, shown]);
      setUndone(false);
      put(next);
    },
    undo: () => {
      const before = earlier.at(-1);
      if (!before) return;
      setEarlier((steps) => steps.slice(0, -1));
      setUndone(true);
      put(before);
    },
    canUndo: earlier.length > 0,
    /** Why the last press was not saved, in words. */
    failed: open ? null : (failure?.words ?? null),
    state: !save.isSuccess || open ? null : undone ? ("undone" as const) : ("saved" as const),
  };
}
export type ProfileSaving = ReturnType<typeof useProfile>;
