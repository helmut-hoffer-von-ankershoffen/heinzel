// What is said of the steps of an answer: a group in one line, how long something took, and what goes on right now.
import type { SchemaAnswerPiece, SchemaStepCount, SchemaStepNow } from "@/api/schema";
import type { Say } from "./talk";

const counted = (say: Say, what: SchemaStepCount["kind"] | "failed" | "running" | "beside", count: number): string =>
  say(count === 1 ? `steps.${what}.one` : `steps.${what}.many`, { count });

/** "2 commands run, 1 web search, 1 step still running". */
export const groupWords = (say: Say, { steps = [], failed, running }: SchemaAnswerPiece): string =>
  [
    ...steps.map(({ kind, count }) => counted(say, kind, count)),
    failed > 0 && counted(say, "failed", failed),
    running > 0 && counted(say, "running", running),
  ]
    .filter(Boolean)
    .join(", ");

export const besideWords = (say: Say, count: number): string => counted(say, "beside", count);

/** "less than a second", "12 seconds", "3 min 5 s", "1 h 20 min". */
export function lasting(say: Say, seconds: number): string {
  if (seconds < 0.95) return say("steps.moment");
  const whole = Math.max(1, Math.round(seconds));
  if (whole < 60) return say(whole === 1 ? "steps.second" : "steps.seconds", { count: whole });
  const minutes = Math.floor(whole / 60);
  if (minutes < 60) return say("steps.minutes", { count: minutes, seconds: whole % 60 });
  return say("steps.hours", { count: Math.floor(minutes / 60), minutes: minutes % 60 });
}

/** From here on the time between two steps is told. */
const TELLS = 3;

/** "Thought for 14 seconds"; empty for a time nobody would notice. */
export function thought(say: Say, seconds: number): string {
  if (seconds < TELLS) return "";
  const whole = Math.round(seconds);
  if (whole < 60) return say("steps.thought.seconds", { count: whole });
  return say("steps.thought.minutes", { count: Math.floor(whole / 60), seconds: whole % 60 });
}

/** What the step does now; `name`: that of the command the answer waits for. */
export function nowWords(say: Say, { kind, title, where }: SchemaStepNow, name = ""): string {
  if (kind === "tool") return title;
  if (kind === "command") return name ? say("steps.command.now", { name }) : say("steps.command.unnamed");
  if (kind === "page") return where ? say("steps.page.now", { site: where }) : say("steps.page.unnamed");
  return say(`steps.${kind}.now`);
}
