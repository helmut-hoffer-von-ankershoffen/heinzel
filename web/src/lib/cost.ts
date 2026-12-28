// What the AI cost, in words. hz knows list prices only: on a plan nobody is billed, so it says what it is worth.
import { t } from "@/i18n";

/** Money as people say it: "less than 1 cent", "4 cents", "$1.30". */
export function cents(usd: number): string {
  if (usd < 0.005) return t("inside.money.little");
  if (usd >= 0.995) return `$${usd.toFixed(2)}`;
  const count = Math.round(usd * 100);
  return count === 1 ? t("inside.money.cent") : t("inside.money.cents", { count });
}

/** "about 42 cents"; an amount under a cent is no zero. */
export function money(usd: number): string {
  return usd < 0.005 ? cents(usd) : t("chat.cost.about", { usd: cents(usd) });
}

/** `usd` in all, `covered` of it by a plan. */
export function costWords(usd: number, covered: number): string {
  const billed = usd - covered;
  if (covered <= 0) return t("chat.cost.billed", { money: money(usd) });
  if (billed < 0.000001) return t("chat.cost.covered", { money: money(covered) });
  return t("chat.cost.both", { billed: money(billed), covered: money(covered) });
}
