// The limits in dollars of an AI that is billed for each answer (ADR 0202): their names, and those in force.
import type { SchemaSettingInfo } from "@/api/client";

export type LimitKey = "all_month_max_usd" | "session_max_usd" | "message_max_usd" | "jobs_day_max_usd";
export type Limits = Record<LimitKey, number>;

/** The limits in force, and which are set above Settings (a variable, or the file HZ_CONFIG names) for good. */
export function limitsIn(settings: SchemaSettingInfo[] = []) {
  const found = (key: LimitKey) => settings.find((setting) => setting.section === "heinzel" && setting.key === key);
  const usd = (key: LimitKey) => Number(found(key)?.value ?? found(key)?.default ?? Number.NaN);
  const limits: Limits = {
    all_month_max_usd: usd("all_month_max_usd"),
    session_max_usd: usd("session_max_usd"),
    message_max_usd: usd("message_max_usd"),
    jobs_day_max_usd: usd("jobs_day_max_usd"),
  };
  if (Object.values(limits).some(Number.isNaN)) return null;
  return { limits, fixed: (key: LimitKey) => ["env", "explicit"].includes(found(key)?.source ?? "") };
}

export const dollars = (usd: number) => `$${Number.isInteger(usd) ? usd : usd.toFixed(2)}`;
