// How hard a model thinks, drawn as five bars: one lit for the least, all for the most.
import { createLucideIcon, type LucideIcon } from "lucide-react";
import type { EffortId, RunsOn } from "./useChatModel";

const BARS = [4, 8, 12, 16, 20];
const bars = (name: EffortId, lit: number): LucideIcon =>
  createLucideIcon(
    `effort-${name}`,
    BARS.map((x, index) => ["path", { d: `M${x} 20v-${4 + index * 3}`, key: x, opacity: index < lit ? 1 : 0.3 }]),
  );

export const EFFORT_SIGN: Record<EffortId, LucideIcon> = {
  low: bars("low", 1),
  medium: bars("medium", 2),
  high: bars("high", 3),
  xhigh: bars("xhigh", 4),
  max: bars("max", 5),
};

/** "Sonnet 5.6 · Medium", or the title alone where the model takes no effort. */
export const runsOnWords = ({ title, effort_title }: RunsOn): string =>
  effort_title ? `${title} · ${effort_title}` : title;

/** The name without its number, for a narrow chat: "Sonnet". */
export const shortTitle = (title: string): string => title.replace(/\s+[\d.]+$/, "") || title;
