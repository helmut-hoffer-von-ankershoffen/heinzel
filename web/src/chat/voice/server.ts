// What hz answers about speech (ADR 0230).
import { api, unwrap } from "@/api/client";

export type Language = "de" | "en";
export type Hearing = {
  ready: boolean;
  most_seconds: number;
  languages: Language[];
  /** What Apple offers and the Mac has not got. */
  missing: Language[];
  /** The Mac could not be asked: this answer says nothing. */
  unsure?: boolean;
  getting?: { language: Language; part: number; over: boolean; problem: string } | null | undefined;
};
export type Words = { text: string; perhaps?: Language | null | undefined };
let known: { at: number; answer: Promise<Hearing> } | null = null;
const asking = new Set<() => void>();
const KNOWN_MS = 5 * 60_000;

/** Whether hz can turn speech into words, asked once in a while and not for every chat. */
export function hearing(afresh = false): Promise<Hearing> {
  if (!afresh && known && Date.now() - known.at < KNOWN_MS) return known.answer;
  const answer = unwrap(api.GET("/heinzel/hearing"));
  known = { at: Date.now(), answer };
  const forget = () => {
    if (known?.answer === answer) known = null;
  };
  // "Not here" may be a Mac that was slow to answer: the next chat asks again.
  answer.then((now) => now.ready || forget(), forget);
  return answer;
}

/** The switch was saved: what hz said before no longer holds, and every open chat asks again. */
export function forgetHearing(): void {
  known = null;
  for (const ask of asking) ask();
}
export function whenForgotten(ask: () => void): () => void {
  asking.add(ask);
  return () => asking.delete(ask);
}

export const hear = (sound: string, signal: AbortSignal): Promise<Words> =>
  unwrap(api.POST("/heinzel/hear", { body: { sound }, signal }));

export const getLanguage = (language: Language): Promise<Hearing> =>
  unwrap(api.POST("/heinzel/hearing-get", { body: { language } }));
export const stopGetting = (): Promise<Hearing> => unwrap(api.POST("/heinzel/hearing-stop"));
