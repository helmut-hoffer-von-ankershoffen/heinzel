// How much of what an AI read came from its token cache: a quiet bar with its share in words, and both amounts below.
// The same stands in "About this answer" and in "This chat so far".
import { t } from "@/i18n";
import { kilo } from "./room";
import { cacheParts, cachePercent, type FromCache } from "./tokenCache";

/** `below`: the sum of both stands above them, so they are told in a way that adds up to it. */
export function CacheBar({ below, ...read }: Readonly<FromCache & { below?: boolean }>) {
  const { cached, fresh } = read;
  const parts = below ? cacheParts(read) : { cached: kilo(cached), fresh: kilo(fresh) };
  if (cached === 0) return <p>{t("cache.none")}</p>;
  return (
    <>
      <p className="flex items-center gap-x-2">
        <span aria-hidden data-cache-bar="" className="h-1.5 w-24 min-w-0 overflow-hidden rounded-full bg-muted">
          <span
            className="block h-full min-w-0.5 rounded-full bg-icon"
            style={{ width: `${(cached / (cached + fresh)) * 100}%` }}
          />
        </span>
        <span className="shrink-0 tabular-nums">{t("cache.share", { percent: cachePercent(read) })}</span>
      </p>
      <p className="tabular-nums">{t("cache.parts", parts)}</p>
    </>
  );
}
