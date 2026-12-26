// Whether a Heinzel can answer with the AI that is chosen now (`hz heinzel level`, ADR 0158). Some ways to an AI only
// answer a question, and one that nobody signed in to answers nothing; one that a key pays for may have reached the
// person's limit. Then every message would fail, so the chat says it beforehand, in hz's own words.
import { useAiAccess, useHeinzelLevel } from "@/api/queries";

export type WrongAi = {
  /** Why it can't answer, in words. */
  says: string;
  /** Set on this Heinzel itself, so its own page changes it and not Settings. */
  own: boolean;
  /** The setting whose limit in dollars it reached, when that is the reason. */
  limit?: string;
};

/** Where a limit in dollars is changed: Settings, with that one setting found. */
export const limitSetting = (setting: string): string => `?settings=&q=${encodeURIComponent(setting)}`;

export function useWrongAi(sessionId: string): WrongAi | null {
  const level = useHeinzelLevel(sessionId).data;
  const access = useAiAccess().data;
  if (!level?.problem || !access || level.runs_as) return null;
  if (level.limit) return { says: level.problem, own: false, limit: level.limit };
  const chosen = level.provider ?? access.selected;
  const option = access.options.find((one) => one.name === chosen);
  // Heinzels work through it and it is signed in, so the reason is another one, such as an exact model that is gone.
  const can = option !== undefined && option.heinzels !== false; // a head from before the field sends none
  if (can && option.status !== "not signed in") return null;
  return { says: level.problem, own: level.provider !== null && !can };
}
