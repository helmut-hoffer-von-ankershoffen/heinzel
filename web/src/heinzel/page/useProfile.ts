// A Heinzel's name and look, saved with the press that changes them: every figure of this window shows the new ones at
// once, and Undo puts back what stood before. A press names only the parts it changes, and hz puts those on what stands
// then: so quick presses never meet each other, and neither does a change made in the chat or elsewhere meanwhile.
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { flushSync } from "react-dom";
import { ApiError, api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { registerReloadHold } from "@/features/runtime/updates/work";
import { heinzelChanged, wasCounted } from "@/heinzel/changed";
import { pressed, takeSnapshot } from "@/heinzel/news";
import { reasonOf, usePress } from "@/heinzel/press";
import type { Look } from "@/heinzel/surprise";
import { t } from "@/i18n";

type Snapshot = components["schemas"]["SessionSnapshot"];
export type Profile = { name: string; appearance: Look };
type Part = "name" | keyof Look;
/** What one press makes different, and how it was before. */
type Step = { parts: Part[]; before: Profile; after: Profile };
/** `request`: hz counts it under this id, and its news name it. */
type Sent = Step & { request: string; back?: true };

const DEFAULT_LOOK: Look = { age: "grown", build: "regular" };
export const profileOf = ({ name, appearance }: Snapshot): Profile => ({
  name,
  appearance: appearance ?? DEFAULT_LOOK,
});

/** One part as text; what nobody has chosen is the same whether it is left out, null or an empty list. */
const partOf = ({ name, appearance }: Profile, part: Part): string => {
  const value = part === "name" ? name : appearance[part];
  return Array.isArray(value) && value.length === 0 ? "null" : JSON.stringify(value ?? null);
};
const same = (a: Profile, b: Profile, parts: readonly Part[]) =>
  parts.every((part) => partOf(a, part) === partOf(b, part));
const differing = (a: Profile, b: Profile): Part[] => {
  const all = new Set(["name", ...Object.keys(a.appearance), ...Object.keys(b.appearance)] as Part[]);
  return [...all].filter((part) => !same(a, b, [part])).toSorted();
};
export const sameProfile = (a: Profile, b: Profile) => differing(a, b).length === 0;

/** `parts` of the one put on the other. */
const putOn = (stands: Profile, { parts, after }: Pick<Step, "parts" | "after">): Profile => {
  const worn = parts.filter((part) => part !== "name").map((part) => [part, after.appearance[part] ?? null]);
  return {
    name: parts.includes("name") ? after.name : stands.name,
    appearance: { ...stands.appearance, ...Object.fromEntries(worn) },
  };
};

const whyNot = (error: unknown): string =>
  // hz's words for a body it can't read are for programmers.
  error instanceof ApiError && error.status === 422
    ? t("page.saveUnread")
    : t("jobs.save.failed", { reason: reasonOf(error) });

/** Presses hz has not answered yet, of any page: they are in this window alone, so it asks before it closes. */
let unanswered = 0;
const stay = (event: BeforeUnloadEvent) => event.preventDefault();
function count(by: 1 | -1) {
  unanswered += by;
  if (unanswered > 0) window.addEventListener("beforeunload", stay);
  else window.removeEventListener("beforeunload", stay);
}
registerReloadHold(() => unanswered > 0);

export function useProfile(page: Snapshot) {
  // Mutation data is replaced by the next press, even if it fails before the page catches up.
  const [acknowledged, setAcknowledged] = useState<Snapshot | null>(null);
  const snapshot =
    acknowledged?.session_id === page.session_id && acknowledged.profile_revision > page.profile_revision
      ? acknowledged
      : page;
  const { session_id: sessionId, profile_revision: revision } = snapshot;
  const client = useQueryClient();
  // The next press can arrive before the query reflects this one. If another snapshot arrives first, keep the
  // newest pending choice on its own parts and take the other parts from that snapshot.
  const [preview, setPreview] = useState<{ snapshot: Snapshot; shown: Profile; sent: Sent } | null>(null);
  const [steps, setSteps] = useState<readonly Step[]>([]);
  /** Why the last press was not saved, and the revision of the look these words stand beside. */
  const [failure, setFailure] = useState<{ words: string; revision: number } | null>(null);
  const press = usePress<Snapshot, Sent>(sessionId, ({ parts }) => `look ${parts.join(" ")}`, {
    send: async ({ parts, request, after: { name, appearance } }) => {
      const body = {
        session_id: sessionId,
        request_id: request,
        name,
        appearance,
        parts,
        expected_revision: revision,
      };
      const ask = () => unwrap(api.POST("/heinzel/profile", { body }));
      // No answer may be a lost one: hz counts the same request once, however often it comes.
      return ask()
        .catch((error) => (error instanceof ApiError ? Promise.reject(error) : ask()))
        .then((now) => {
          // A 503 with a body comes as an answer (`unwrap`), and is none of hz's to this.
          if (now.session_id !== sessionId) throw new Error("Invalid profile acknowledgement");
          return now;
        })
        .catch(async (error) => {
          // The answer was lost and the press was not: hz names it, and then it is saved, whatever the browser says.
          // So it is when something on the way, or hz after it had saved, answered with an error of a server. A no of hz
          // is a 4xx: nothing was saved.
          const refused = error instanceof ApiError && error.status < 500;
          if (refused || !(await wasCounted(client, sessionId, request))) throw error;
          return client.getQueryData<Snapshot>(keys.heinzel.session(sessionId)) ?? snapshot;
        });
    },
    shows: (step) => {
      const { name, appearance } = putOn(
        profileOf(client.getQueryData<Snapshot>(keys.heinzel.session(sessionId)) ?? snapshot),
        step,
      );
      const { parts, request } = step;
      const look = {
        ...(parts.includes("name") ? { name } : {}),
        ...(parts.some((part) => part !== "name") ? { appearance } : {}),
      };
      const off = pressed(client, sessionId, look, request);
      count(1);
      return () => {
        count(-1); // hz has answered; also when its page is gone by then
        off();
      };
    },
    takes: async (now) => {
      // A read that began before the press would bring the old look back: it is asked anew.
      await client.cancelQueries({ queryKey: keys.heinzel.session(sessionId), exact: true });
      setAcknowledged((last) => (last && last.profile_revision >= now.profile_revision ? last : now));
      takeSnapshot(client, now);
      void heinzelChanged(client, [sessionId]);
    },
    refused: () => heinzelChanged(client, [sessionId]),
  });
  const profile = profileOf(snapshot);
  const shown = preview ? (preview.snapshot === snapshot ? preview.shown : putOn(profile, preview.sent)) : profile;
  // The words go when a newer look is there.
  if (failure && revision > failure.revision) setFailure(null);
  const put = (step: Omit<Sent, "request">) => {
    setFailure(null);
    const sent = { ...step, request: crypto.randomUUID() };
    // Even several clicks in the same turn must each start from the preceding choice.
    flushSync(() => setPreview({ snapshot, shown: putOn(shown, step), sent }));
    press.mutate(sent, {
      onSettled: () => setPreview((open) => (open?.sent.request === sent.request ? null : open)),
      onError: (error) => {
        setSteps([]);
        const now = client.getQueryData<Snapshot>(keys.heinzel.session(sessionId))?.profile_revision ?? revision;
        setFailure({ words: whyNot(error), revision: now });
      },
    });
  };
  const last = steps.at(-1);
  // Somebody else changed the same part since then: an Undo of ours would take that away with it.
  const back = last && same(shown, last.after, last.parts) ? last : null;
  const { variables: newest } = press;
  const stands = press.isSuccess && newest && same(shown, newest.after, newest.parts);
  return {
    shown,
    change: (next: Profile) => {
      const after = { ...next, name: next.name.trim() };
      const parts = differing(shown, after);
      if (parts.length === 0) return;
      const step = { parts, before: shown, after };
      setSteps(back ? [...steps, step] : [step]);
      put(step);
    },
    undo: () => {
      if (!back) return;
      setSteps(steps.slice(0, -1));
      put({ parts: back.parts, before: back.after, after: back.before, back: true });
    },
    canUndo: back !== null,
    /** Why the last press was not saved, in words. */
    failed: press.isPending ? null : (failure?.words ?? null),
    /** What to say of the last press: nothing any more once somebody else has changed the same part. */
    state: press.slow ? ("saving" as const) : !stands ? null : newest.back ? ("undone" as const) : ("saved" as const),
  };
}
export type ProfileSaving = ReturnType<typeof useProfile>;
