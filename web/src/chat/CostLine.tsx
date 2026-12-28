// Under an answer: what it cost, where a key pays by use. On a plan nobody is billed, so no money is spoken of.
import type { SchemaSessionMessage } from "@/api/schema";
import { costWords } from "@/lib/cost";

export function CostLine({ message }: { message: SchemaSessionMessage }) {
  const { billing, cost_usd: usd } = message;
  if (billing !== "api" || usd == null) return null;
  return (
    <p data-cost="" className="text-xs text-muted-foreground">
      {costWords(usd, 0)}
    </p>
  );
}
