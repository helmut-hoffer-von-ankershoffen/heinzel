// The onboarding wizard's steps and how far this browser got: the step it was on, the steps finished or skipped,
// and whether the person closed it. Answers themselves are written through hz (`hz system config set`), not here.
import { useSyncExternalStore } from "react";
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

const KNOWN = "hz.onboarding.known";

/** Whether hz called the profile complete when this browser last heard of it. */
export function profileWasComplete(): boolean {
  try {
    return localStorage.getItem(KNOWN) === "true";
  } catch {
    return false;
  }
}

export function keepProfileComplete(complete: boolean): void {
  try {
    if (complete) localStorage.setItem(KNOWN, "true");
    else localStorage.removeItem(KNOWN);
  } catch {
    // Not remembered: a slow first answer gates the next start.
  }
}

/** What decides whether the wizard is shown; `Onboarding` owns these, `wizardOpen` is the one rule. */
export type OpenState = {
  /** `?settings` is in the URL: Settings is open over everything. */
  settings: boolean;
  /** `?onboarding` is in the URL. */
  asked: boolean;
  /** The profile is incomplete. */
  first: boolean;
  /** No profile answer yet. */
  unknown: boolean;
  /** The first read's grace period is over; it never is for someone hz knew last time. */
  waited: boolean;
  /** The first read failed. */
  failed: boolean;
  /** Closed while the profile was unknown. */
  temporarilyHidden: boolean;
  /** Opened by itself on this visit and not closed. */
  auto: boolean;
  /** Saved progress that was not closed. */
  unfinished: boolean;
};

export const wizardOpen = (s: OpenState) =>
  !(
    s.settings ||
    (s.temporarilyHidden && s.unknown) ||
    (s.unknown && !s.asked && !s.waited && !s.failed) ||
    (!s.asked && !s.first && !s.unknown && !s.auto && !s.unfinished)
  );

// The Shell mounts one wizard; Home reads whether it is open (c2s.4) to keep setup findings behind it.
let open = false;
const listeners = new Set<() => void>();

/** Called by the mounted wizard when `wizardOpen` changes. */
export function publishOnboardingOpen(next: boolean): void {
  if (open === next) return;
  open = next;
  for (const listener of listeners) listener();
}

/** Whether the setup wizard is open now, from anywhere in the app. */
export function useOnboardingOpen(): boolean {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => open,
    () => false,
  );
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
