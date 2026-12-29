// Small money as people say it: "4 cents", "$1.30".
import type { SchemaSessionMessage } from "@/api/schema";
import { t } from "@/i18n";

export function cents(usd: number): string {
  if (usd < 0.005) return t("inside.money.little");
  if (usd >= 0.995) return `$${usd.toFixed(2)}`;
  const count = Math.round(usd * 100);
  return count === 1 ? t("inside.money.cent") : t("inside.money.cents", { count });
}

/** Who pays for its answers: a subscription, or the person by use. Before the first answer nobody knows. */
export type Pays = "subscription" | "use" | null;
export function whoPays(messages: readonly SchemaSessionMessage[]): Pays {
  const billing = messages.findLast(({ role, billing }) => role === "assistant" && billing)?.billing;
  return billing === "plan" ? "subscription" : billing === "api" ? "use" : null;
}

/** A limit as the person set it: "$20", "$0.50". */
export const dollars = (usd: number): string => `$${Number.isInteger(usd) ? usd.toLocaleString("en") : usd.toFixed(2)}`;

/** "12 seconds", "3 minutes", "1 h 20 min". */
export function howLong(seconds: number): string {
  if (seconds < 60) return seconds === 1 ? t("inside.time.second") : t("inside.time.seconds", { count: seconds });
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return minutes === 1 ? t("inside.time.minute") : t("inside.time.minutes", { count: minutes });
  return t("inside.time.hours", { hours: Math.floor(minutes / 60), minutes: minutes % 60 });
}
