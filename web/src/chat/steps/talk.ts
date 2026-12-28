// The steps of an answer stand in the talk, in the language of the person (ADR 0252). The same rows are drawn in "Look
// inside", which is English like the rest of the app: there nobody provides a language.
import { createContext, useCallback, useContext } from "react";
import { type Language, tIn } from "@/i18n";
import type { StepsKey } from "@/messages/steps";

export type Say = (key: StepsKey, values?: Record<string, string | number>) => string;

/** The language of the talk around; null outside of one. */
export const Talk = createContext<Language | null>(null);

export const useInTalk = (): boolean => useContext(Talk) !== null;

export function useSay(): Say {
  const language = useContext(Talk) ?? "English";
  return useCallback((key, values) => tIn(language, key, values), [language]);
}
