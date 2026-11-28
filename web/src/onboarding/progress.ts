// The onboarding wizard's steps and how far this browser got: the step it was on, the steps finished or skipped,
// and whether the person closed it. Answers themselves are written through hz (`hz system config set`), not here.
import type { SchemaProfile } from "@/api/client";

export const STEPS = ["you", "team", "look", "ai", "connectors", "notifications", "first"] as const;
export type StepId = (typeof STEPS)[number];

export type Progress = { step: StepId; visited: StepId[]; closed: boolean };

const KEY = "hz.onboarding";
const START: Progress = { step: "you", visited: [], closed: false };

export function loadProgress(): Progress {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? "null") as Partial<Progress> | null;
    if (!saved) return START;
    const step = STEPS.includes(saved.step as StepId) ? (saved.step as StepId) : "you";
    const visited = (saved.visited ?? []).filter((id): id is StepId => STEPS.includes(id as StepId));
    return { step, visited, closed: saved.closed === true };
  } catch {
    return START;
  }
}

export function saveProgress(progress: Progress): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(progress));
  } catch {
    // Not remembered: the wizard starts at the first step next time.
  }
}

/** Doctor and the wizard use the same profile readiness from `hz org show`. */
export const setupIncomplete = (profile: SchemaProfile | undefined) => profile?.complete === false;

/** The roles `org.role` accepts, in this order, with the labels people choose by (the same the server gives Settings). */
export const ROLES = [
  ["engineer", "IC - Engineer"],
  ["engineering-manager", "EM - Engineering Manager"],
  ["product-manager", "PM - Product Manager"],
  ["program-manager", "TPM - Program Manager"],
] as const;
