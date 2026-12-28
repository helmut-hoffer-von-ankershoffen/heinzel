// How a Heinzel is, in words (ADR 0221). hz works it out from what happened and sends it with the list of Heinzels; the
// face is drawn by `HeinzelAvatar`. Nothing here derives a mood, and no word blames the person: a question is open, a
// suggestion did not fit.
import type { components } from "@/api/schema";
import { MOODS, type Mood } from "@/components/heinzel";
import { type MessageKey, t } from "@/i18n";
import { momentWords } from "./jobs/when";

export type HeinzelMood = components["schemas"]["HeinzelMood"];
type Fact = components["schemas"]["MoodFact"];

/** The mood to draw; none from an older hz, or one this app does not know yet. */
export function knownMood(mood: HeinzelMood | null | undefined): Mood | undefined {
  return mood && (MOODS as readonly string[]).includes(mood.mood) ? mood.mood : undefined;
}

/** In the chat you have open nobody is asleep. */
export function moodHere(mood: HeinzelMood | null | undefined): Mood | undefined {
  const known = knownMood(mood);
  return known === "asleep" ? "calm" : known;
}

export const moodWord = (mood: Mood): string => t(`mood.${mood}`);

/** Whether the word belongs beside the face for everybody; one who is calm or asleep is as one expects. */
export const tellsMood = (mood: Mood | undefined): boolean =>
  mood !== undefined && mood !== "calm" && mood !== "asleep";

function factWords({ kind, title, times = 1, at }: Fact, zone: string | undefined): string {
  const key = `mood.fact.${kind}${times > 1 ? ".times" : ""}` as MessageKey;
  const quoted = title ? `“${title}”` : t("mood.aJob");
  const about = kind === "exchanged" ? title || t("mood.another") : quoted;
  return t(key, { title: about, count: times, when: momentWords(at, zone) });
}

/** One line under the name: what it says itself, else what led there, the newest first; empty when there is nothing. */
export function moodLine(mood: HeinzelMood | null | undefined, zone?: string): string {
  if (!mood || !knownMood(mood)) return "";
  if (mood.said) return `“${mood.said}”`;
  return (mood.facts ?? [])
    .slice(0, 2)
    .map((fact) => factWords(fact, zone))
    .join(" · ");
}
