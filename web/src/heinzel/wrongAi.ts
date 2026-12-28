// Whether a Heinzel can answer with the AI that is chosen now (`hz heinzel level`, ADR 0158). Some ways to an AI only
// answer a question, and one that nobody signed in to answers nothing; one that a key pays for may have reached the
// person's limit. Then every message would fail, so the chat says it beforehand, in hz's own words.

import { useAiAccess, useHeinzelLevel } from "@/api/queries";
import type { components } from "@/api/schema";
import { useThere } from "@/api/there";

type Option = components["schemas"]["AccessOption"];

export type WrongAi = {
  /** Why it can't answer, in words. */
  says: string;
  /** Set on this Heinzel itself, so its own page changes it and not Settings. */
  own: boolean;
  /** The setting whose limit in dollars it reached, when that is the reason. */
  limit?: string;
  /** The AI that can't, by the name people know; none when none is chosen or its plugin is gone. */
  title?: string;
  /** What that AI waits for; without it, Heinzels can't work through it at all. */
  lacks?: "sign-in" | "key";
  /** The command that signs in, for whoever likes one. */
  command?: string;
  /** Another AI that is signed in on a plan, so one press is enough and it costs nothing more. */
  ready?: { name: string; title: string };
};

/** Where a limit in dollars is changed: Settings, with that one setting found. */
export const limitSetting = (setting: string): string => `?settings=&q=${encodeURIComponent(setting)}`;

/** Heinzels work through it; a head from before the field sends none. */
const works = (option: Option) => option.heinzels !== false;
const isReady = (option: Option) =>
  works(option) && !option.key && (option.status === "signed in" || option.status === "tested");

export function useWrongAi(sessionId: string): WrongAi | null {
  const level = useHeinzelLevel(sessionId).data;
  const access = useAiAccess().data;
  const there = useThere(sessionId);
  if (there) return level?.problem && !level.runs_as ? { says: level.problem, own: false } : null; // mended there
  if (!level?.problem || !access || level.runs_as) return null;
  if (level.limit) return { says: level.problem, own: false, limit: level.limit };
  const chosen = level.provider ?? access.selected;
  const option = access.options.find((one) => one.name === chosen);
  // Heinzels work through it and it is signed in, so the reason is another one, such as an exact model that is gone.
  const can = option !== undefined && works(option);
  if (can && option.status !== "not signed in") return null;
  const other = access.options.find((one) => one.name !== chosen && isReady(one));
  return {
    says: level.problem,
    own: level.provider !== null && !can,
    title: option?.title,
    lacks: can ? (option.key === "missing" ? "key" : "sign-in") : undefined,
    command: can && option.key !== "missing" ? option.fix || undefined : undefined,
    ready: other && { name: other.name, title: other.title },
  };
}

/** The same before there is any Heinzel: the AI this hz uses waits for a sign-in, so the first one couldn't answer. */
export function useFirstWrongAi(): WrongAi | null {
  const access = useAiAccess().data;
  const option = access?.options.find((one) => one.name === access.selected);
  if (!option || !works(option) || option.status !== "not signed in") return null;
  const key = option.key === "missing";
  return {
    says: option.detail,
    own: false,
    title: option.title,
    lacks: key ? "key" : "sign-in",
    command: key ? undefined : option.fix || undefined,
  };
}
