// What is said of the steps of an answer: a group in one line, how long something took, and what goes on right now.
import type {
  SchemaAnswerPiece,
  SchemaDoneCall,
  SchemaDoneCommand,
  SchemaStepCount,
  SchemaStepNow,
} from "@/api/schema";
import type { Say } from "./talk";

const counted = (
  say: Say,
  what: SchemaStepCount["kind"] | "failed" | "stopped" | "running" | "beside",
  count: number,
): string => say(count === 1 ? `steps.${what}.one` : `steps.${what}.many`, { count });

/** "2 commands run, 1 web search, 1 step still running". */
export const groupWords = (say: Say, { steps = [], failed, stopped = 0, running }: SchemaAnswerPiece): string =>
  [
    ...steps.map(({ kind, count }) => counted(say, kind, count)),
    failed > 0 && counted(say, "failed", failed),
    stopped > 0 && counted(say, "stopped", stopped),
    running > 0 && counted(say, "running", running),
  ]
    .filter(Boolean)
    .join(", ");

/** How a step stands, and of several commands how many did not work: "Worked", "2 of 3 commands did not work". */
export function howWords(say: Say, call: SchemaDoneCall): string {
  const { status, by_you, commands = [], commands_failed: count = 0, not_begun = 0 } = call;
  const all = commands.length + not_begun;
  const some =
    count > 0 && all > 1 && say(count === 1 ? "steps.how.oneFailed" : "steps.how.someFailed", { count, all });
  if (status === "failed" && some) return some;
  const how = say(status === "stopped" && by_you ? "steps.how.stoppedByYou" : `steps.how.${status}`);
  return some ? `${how} · ${some}` : how;
}

/** How one command of several stands. */
export function commandWords(say: Say, { state, how, code, by_you }: SchemaDoneCommand): string {
  if (state === "running" || !how) return say("steps.how.running");
  if (how === "stopped") return say(by_you ? "steps.how.stoppedByYou" : "steps.how.stopped");
  if (how !== "ended") return say(`steps.how.${how}`);
  return state === "done" ? say("steps.how.completed") : say("steps.how.code", { code: code ?? 0 });
}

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
export function nowWords(say: Say, { kind, title, where, count = 1 }: SchemaStepNow, name = ""): string {
  if (kind === "tool") return title;
  if (kind === "helper" && count > 1) return say("steps.helper.nowMany", { count });
  if (kind === "command") return name ? say("steps.command.now", { name }) : say("steps.command.unnamed");
  if (kind === "page") return where ? say("steps.page.now", { site: where }) : say("steps.page.unnamed");
  return say(`steps.${kind}.now`);
}
