// What the AI cost, in words. hz knows list prices only: on a plan nobody is billed, so it says what it is worth.
import { t } from "@/i18n";

/** "about $0.42"; an amount under a cent is no zero. */
export function money(usd: number): string {
  return usd < 0.01 ? t("chat.cost.little") : t("chat.cost.about", { usd: `$${usd.toFixed(2)}` });
}

/** `usd` in all, `covered` of it by a plan. */
export function costWords(usd: number, covered: number): string {
  const billed = usd - covered;
  if (covered <= 0) return t("chat.cost.billed", { money: money(usd) });
  if (billed < 0.000001) return t("chat.cost.covered", { money: money(covered) });
  return t("chat.cost.both", { billed: money(billed), covered: money(covered) });
}
