// Whether a Heinzel can answer with the AI that is chosen now (`hz heinzel level`, ADR 0158). Some ways to an AI only
// answer a question, and one that nobody signed in to answers nothing; then every message would fail, so the chat says it
// beforehand, in hz's own words.
import { useAiAccess, useHeinzelLevel } from "@/api/queries";

export type WrongAi = {
  /** Why it can't answer, in words. */
  says: string;
  /** Set on this Heinzel itself, so its own page changes it and not Settings. */
  own: boolean;
};

export function useWrongAi(sessionId: string): WrongAi | null {
  const level = useHeinzelLevel(sessionId).data;
  const access = useAiAccess().data;
  if (!level?.problem || !access || level.runs_as) return null;
  const chosen = level.provider ?? access.selected;
  const option = access.options.find((one) => one.name === chosen);
  // Heinzels work through it and it is signed in, so the reason is another one, such as an exact model that is gone.
  const can = option !== undefined && option.heinzels !== false; // a head from before the field sends none
  if (can && option.status !== "not signed in") return null;
  return { says: level.problem, own: level.provider !== null && !can };
}
