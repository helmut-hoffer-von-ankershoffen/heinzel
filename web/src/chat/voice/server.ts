// What hz answers about speech (ADR 0230).
import { api, unwrap } from "@/api/client";

export type Language = "de" | "en";
export type Hearing = {
  ready: boolean;
  most_seconds: number;
  languages: Language[];
  /** What Apple offers and the Mac has not got. */
  missing: Language[];
  getting?: { language: Language; part: number; over: boolean; problem: string } | null | undefined;
};
export type Words = { text: string; perhaps?: Language | null | undefined };
let known: { at: number; answer: Promise<Hearing> } | null = null;
const KNOWN_MS = 5 * 60_000;

/** Whether hz can turn speech into words, asked once in a while and not for every chat. */
export function hearing(afresh = false): Promise<Hearing> {
  if (!afresh && known && Date.now() - known.at < KNOWN_MS) return known.answer;
  const answer = unwrap(api.GET("/heinzel/hearing"));
  known = { at: Date.now(), answer };
  answer.catch(() => {
    known = null;
  });
  return answer;
}

export const forgetHearing = () => {
  known = null;
};

export const hear = (sound: string, signal: AbortSignal): Promise<Words> =>
  unwrap(api.POST("/heinzel/hear", { body: { sound }, signal }));

export const getLanguage = (language: Language): Promise<Hearing> =>
  unwrap(api.POST("/heinzel/hearing-get", { body: { language } }));
export const stopGetting = (): Promise<Hearing> => unwrap(api.POST("/heinzel/hearing-stop"));
