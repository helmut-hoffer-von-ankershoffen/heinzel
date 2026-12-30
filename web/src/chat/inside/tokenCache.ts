// What came from the token cache of an AI, in numbers a person can add up.

/** What was read: from the cache, and anew. */
export type FromCache = { cached: number; fresh: number };

/** "99%": never all of it while something was new, and never nothing while something was not. */
export function cachePercent({ cached, fresh }: FromCache): string {
  const percent = Math.round((cached / (cached + fresh)) * 100);
  if (percent === 0 && cached > 0) return "<1%";
  return `${percent === 100 && fresh > 0 ? 99 : percent}%`;
}

/**
 * Both parts, as `kilo` says their sum: 64.1K are 63.6K and 0.5K. The smaller one is told as it is and the larger one is
 * the rest, so that what is read adds up.
 */
export function cacheParts({ cached, fresh }: FromCache): { cached: string; fresh: string } {
  const all = cached + fresh;
  if (all < 1000) return { cached: String(cached), fresh: String(fresh) };
  const few = Math.min(cached, fresh);
  const small = tenths(few);
  // Below 0.1K it is told to the token: it is there, and 0K would say that it isn't.
  const [told, less] = few < 50 ? [String(few), few] : [small.says, small.is];
  const { size, unit, is } = tenths(all);
  const most = `${Number(((is - less) / size).toFixed(1))}${unit}`;
  return cached < fresh ? { cached: told, fresh: most } : { cached: most, fresh: told };
}

/** A count to a tenth of its unit, as `kilo` rounds it. */
function tenths(tokens: number) {
  const [size, unit] = tokens < 999_950 ? [1000, "K"] : [1_000_000, "M"];
  const rounded = Number((tokens / size).toFixed(1));
  return { size, unit, is: rounded * size, says: `${rounded}${unit}` };
}
