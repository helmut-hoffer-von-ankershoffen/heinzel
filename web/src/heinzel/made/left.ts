// The time left until a moment, as a widget says it.
import { t } from "@/i18n";

/** "5 d 14 h", "14 h 03 min", "03:12": the two parts that matter. */
export function left(until: string, now: Date): string {
  const seconds = Math.max(0, Math.round((new Date(until).getTime() - now.getTime()) / 1000));
  if (!seconds) return t("made.over");
  const [days, hours, minutes] = [
    Math.floor(seconds / 86_400),
    Math.floor(seconds / 3600) % 24,
    Math.floor(seconds / 60) % 60,
  ];
  if (days) return t("made.days", { days, hours });
  const two = (part: number) => String(part).padStart(2, "0");
  return hours ? t("made.hours", { hours, minutes: two(minutes) }) : `${two(minutes)}:${two(seconds % 60)}`;
}
