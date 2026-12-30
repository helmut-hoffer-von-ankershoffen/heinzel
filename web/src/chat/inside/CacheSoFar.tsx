// The token cache in "This chat so far": what all answers had from it, how many used it, this month's share over all
// Heinzels, and until when it holds. Where no AI of this chat says what its cache gave, nothing stands here.
import { useId } from "react";
import type { SchemaChatInside, SchemaUsageTotal } from "@/api/schema";
import { t } from "@/i18n";
import { timeOfDay } from "@/lib/dayTime";
import { useAgainAt } from "@/lib/useAgainAt";
import { CacheBar } from "./CacheBar";
import { kilo } from "./room";
import { cachePercent } from "./tokenCache";

/** Changes by itself once the moment has passed. */
function Holds({ until }: { until: string }) {
  useAgainAt([until]);
  return (
    <p className="text-xs text-muted-foreground">
      {Date.parse(until) > Date.now() ? t("cache.holds", { time: timeOfDay(until) }) : t("cache.over")}
    </p>
  );
}

export function CacheSoFar({
  soFar: { cache, answers },
  month,
  until,
}: Readonly<{
  soFar: SchemaChatInside["so_far"];
  month: SchemaUsageTotal | undefined;
  /** Until when the cache holds for the next question; null where hz can't tell. */
  until: string | null;
}>) {
  const heading = useId();
  if (!cache || cache.cached_tokens + cache.new_tokens === 0) return null;
  // An hz before this one says nothing of the month.
  const all = { cached: month?.cached_tokens ?? 0, fresh: month?.new_tokens ?? 0 };
  const silent = answers - cache.answers;
  const rows: [string, string][] = [
    [
      t("cache.used"),
      t(cache.answers === 1 ? "cache.used.one" : "cache.used.of", { used: cache.used, all: cache.answers }),
    ],
  ];
  if (cache.stored_tokens > 0) rows.unshift([t("cache.storedSoFar"), kilo(cache.stored_tokens)]);
  if (all.cached > 0) rows.push([t("cache.month"), cachePercent(all)]);
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-1.5 text-sm">
      <h5 id={heading} className="font-medium">
        {t("cache")}
      </h5>
      <CacheBar cached={cache.cached_tokens} fresh={cache.new_tokens} />
      <dl className="grid grid-cols-[minmax(0,1fr)_minmax(0,auto)] gap-x-4 gap-y-1.5">
        {rows.map(([name, value]) => (
          <div key={name} className="contents">
            <dt className="text-muted-foreground">{name}</dt>
            <dd className="text-right tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {silent > 0 && (
        <p className="text-xs text-muted-foreground">
          {t(silent === 1 ? "cache.silent.one" : "cache.silent", { count: silent })}
        </p>
      )}
      {until && <Holds until={until} />}
    </section>
  );
}
