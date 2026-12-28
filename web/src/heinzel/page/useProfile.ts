// A Heinzel's name and look, saved with the press that changes them: the page shows the new ones at once, and Undo puts
// back what stood before. One after the other, each over what hz answered to the one before, so quick presses never meet
// each other; a change made elsewhere meanwhile (the chat, the CLI) is refused by hz and shown, never written over.

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api, problem } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { heinzelChanged, heinzelIs } from "@/heinzel/changed";
import type { Look } from "@/heinzel/surprise";

type Snapshot = components["schemas"]["SessionSnapshot"];
export type Profile = { name: string; appearance: Look };

const DEFAULT_LOOK: Look = { age: "grown", build: "regular" };
export const sameProfile = (a: Profile, b: Profile) =>
  a.name === b.name && JSON.stringify(a.appearance) === JSON.stringify(b.appearance);
export const profileOf = ({ name, appearance }: Snapshot): Profile => ({
  name,
  appearance: appearance ?? DEFAULT_LOOK,
});

export function useProfile(snapshot: Snapshot) {
  const { session_id: sessionId, profile_revision: revision } = snapshot;
  const client = useQueryClient();
  const saved = profileOf(snapshot);
  const [wanted, setWanted] = useState<Profile | null>(null);
  const [earlier, setEarlier] = useState<Profile[]>([]);
  const [undone, setUndone] = useState(false);
  /** What hz answered to our last save. */
  const [ours, setOurs] = useState<Profile | null>(null);
  // The revision on the screen; after a save of ours the one hz answered with, before the page has drawn it.
  const seen = useRef(revision);
  const save = useMutation({
    scope: { id: `heinzel-profile-${sessionId}` },
    mutationFn: async ({ name, appearance }: Profile) => {
      const { data, error, response } = await api.POST("/heinzel/profile", {
        body: {
          session_id: sessionId,
          request_id: crypto.randomUUID(),
          name: name.trim(),
          appearance,
          expected_revision: seen.current,
        },
      });
      if (!response.ok || !data) throw problem(response.status, error);
      if (data.session_id !== sessionId) throw new Error("Invalid profile acknowledgement");
      seen.current = data.profile_revision;
      return data;
    },
    onSuccess: (data, sent) => {
      heinzelIs(client, data);
      setOurs(profileOf(data));
      setWanted((now) => (now === sent ? null : now)); // a newer press is still on its way
      void heinzelChanged(client, [sessionId], [keys.heinzel.session(sessionId)]);
    },
    onError: () => {
      setWanted(null);
      setEarlier([]);
      void heinzelChanged(client, [sessionId]);
    },
  });
  if (!save.isPending) seen.current = revision;
  const shown = wanted ?? saved;
  // Somebody changed it since then, in the chat or elsewhere: an Undo of ours would take that away with it.
  const passed = ours !== null && wanted === null && !sameProfile(ours, saved);
  const steps = passed ? [] : earlier;
  const put = (next: Profile) => {
    setWanted(next);
    save.mutate(next);
  };
  return {
    shown,
    change: (next: Profile) => {
      if (sameProfile(next, shown)) return;
      setEarlier([...steps, shown]);
      setUndone(false);
      put(next);
    },
    undo: () => {
      const before = steps.at(-1);
      if (!before) return;
      setEarlier(steps.slice(0, -1));
      setUndone(true);
      put(before);
    },
    canUndo: steps.length > 0,
    state: save.isError
      ? ("failed" as const)
      : !save.isSuccess || wanted || passed
        ? null
        : undone
          ? ("undone" as const)
          : ("saved" as const),
  };
}
export type ProfileSaving = ReturnType<typeof useProfile>;
