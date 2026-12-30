// "This chat so far": how many messages, what they cost and how long it worked, then what all Heinzels used today and
// this month beside the limit a person set; and what came from the token cache.
import type { SchemaChatInside, SchemaSessionSnapshot } from "@/api/schema";
import { t } from "@/i18n";
import { CacheSoFar } from "./CacheSoFar";
import { useSpent } from "./facts";
import { cents, dollars, howLong, type Pays } from "./money";

function costOf({ answers, unpriced, cost_usd: cost, covered_usd: covered }: SchemaChatInside["so_far"]): string {
  if (covered > 0 && covered >= cost) return t("inside.far.covered");
  if (answers > 0 && unpriced === answers) return t("inside.far.unknown");
  const money = cents(cost);
  return unpriced > 0 ? t("inside.far.part", { money }) : money;
}

export function SoFar({
  name,
  soFar,
  costs,
  pays,
  cachedUntil,
}: Readonly<{
  name: string;
  soFar: SchemaChatInside["so_far"];
  costs: SchemaSessionSnapshot["costs"] | undefined;
  pays: Pays;
  cachedUntil: string | null;
}>) {
  const spent = useSpent("month").data;
  if (soFar.messages === 0) return <p className="text-sm text-muted-foreground">{t("inside.far.none")}</p>;
  const rows: [string, string][] = [
    [t("inside.far.messages"), String(soFar.messages)],
    [
      t("inside.far.cost"),
      pays === "subscription" && soFar.cost_usd <= soFar.covered_usd ? t("inside.far.covered") : costOf(soFar),
    ],
    [t("inside.far.worked"), howLong(soFar.seconds)],
  ];
  if (spent && pays !== "subscription") {
    const month = cents(Math.max(0, spent.month.cost_usd - spent.month.covered_usd));
    const most = costs?.all_month_max_usd;
    rows.push([t("inside.far.today"), cents(spent.today.cost_usd)]);
    rows.push([t("inside.far.month"), most ? t("inside.far.of", { spent: month, most: dollars(most) }) : month]);
  }
  return (
    <>
      <dl className="grid grid-cols-[minmax(0,1fr)_minmax(0,auto)] gap-x-4 gap-y-1.5 text-sm">
        {rows.map(([name, value]) => (
          <div key={name} className="contents">
            <dt className="text-muted-foreground">{name}</dt>
            <dd className="text-right tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {costs && pays === "use" && (
        <p className="text-xs text-muted-foreground">
          {t("inside.ai.most", { most: dollars(costs.message_max_usd) })}{" "}
          {t("inside.ai.month", { spent: cents(costs.spent_usd ?? 0), most: dollars(costs.session_max_usd), name })}
        </p>
      )}
      <CacheSoFar soFar={soFar} month={spent?.month} until={cachedUntil} />
    </>
  );
}
