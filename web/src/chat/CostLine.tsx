// Under an answer: what the AI cost for it, on a plan what it is worth.
import type { SchemaSessionMessage } from "@/api/schema";
import { t } from "@/i18n";
import { costWords } from "@/lib/cost";

export function CostLine({ message }: { message: SchemaSessionMessage }) {
  const { billing, cost_usd: usd } = message;
  if (!billing || (usd == null && billing === "api")) return null;
  return (
    <p data-cost="" className="text-xs text-muted-foreground">
      {usd == null ? t("chat.cost.unknown") : costWords(usd, billing === "plan" ? usd : 0)}
    </p>
  );
}
