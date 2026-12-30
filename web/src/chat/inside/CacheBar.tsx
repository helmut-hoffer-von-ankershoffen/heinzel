// How much of what an AI read came from its token cache: a quiet bar with its share in words, and both amounts below.
// The same stands in "About this answer" and in "This chat so far".
import { t } from "@/i18n";
import { cacheParts, cachePercent, type FromCache } from "./tokenCache";

export function CacheBar(read: Readonly<FromCache>) {
  const { cached, fresh } = read;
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
      <p className="tabular-nums">{t("cache.parts", cacheParts(read))}</p>
    </>
  );
}
