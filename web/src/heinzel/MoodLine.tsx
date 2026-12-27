// One line under a Heinzel's name on its page: what it says of how it is, or what led there (ADR 0221).
import { useCalendarZone } from "@/layout/agenda";
import { type HeinzelMood, moodLine } from "./mood";

export function MoodLine({ mood }: { mood: HeinzelMood | null | undefined }) {
  const line = moodLine(mood, useCalendarZone());
  if (!line) return null;
  return (
    <p data-mood-line className="text-sm text-muted-foreground [overflow-wrap:anywhere]">
      {line}
    </p>
  );
}
