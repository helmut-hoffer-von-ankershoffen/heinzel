// What the Doctor page's process activity section says about one report: names, figures and the share bar's parts.
// Pure functions over the generated types; the words match the CLI view (`hz system doctor activity`).
import type { components } from "@/api/schema";
import { t } from "@/i18n";
import type { ShareData } from "./ShareBar";

export type Process = components["schemas"]["ProcessActivity"];
export type ActivityWindow = components["schemas"]["ActivityWindow"];
type Bucket = components["schemas"]["ActivityBucket"];
type Head = components["schemas"]["HeadShare"];

const NAMED = 4;
const KINDS = new Set(["connector", "job", "operation"]);

export const windowOf = (process: Process, seconds: number): ActivityWindow | undefined =>
  process.windows?.find((window) => window.seconds === seconds);

export const percent = (value: number) => (value >= 10 ? `${Math.round(value)}%` : `${value.toFixed(1)}%`);

export const processName = (process: Process) => `${process.facts.name} ${process.facts.role}`;

/** The buckets of a window, busiest first, whatever order they came in. */
export const ranked = (window: ActivityWindow): Bucket[] =>
  [...(window.buckets ?? [])].sort((a, b) => b.cpu_percent - a.cpu_percent);

/** `connector github`; areas, libraries and native time are named as they are. */
export const bucketName = (bucket: Bucket) => (KINDS.has(bucket.kind) ? `${bucket.kind} ${bucket.name}` : bucket.name);

/** The stacked bar: the busiest buckets, then one `N others` part; none when no bucket has time. */
export function sharesOf(window: ActivityWindow): ShareData | null {
  const buckets = ranked(window).filter((bucket) => bucket.share > 0);
  if (buckets.length === 0) return null;
  let named = buckets.slice(0, NAMED);
  let rest = buckets.slice(NAMED);
  if (rest.length === 1) {
    named = buckets.slice(0, NAMED + 1);
    rest = [];
  }
  const seen = new Set<string>();
  const segments = named.map((bucket) => {
    let label = bucket.name.replace(/^library /, "");
    if (seen.has(label)) label = `${bucket.kind} ${bucket.name}`;
    seen.add(label);
    return { label, share: bucket.share, detail: bucket.plugin ?? bucket.kind };
  });
  if (rest.length > 0) {
    segments.push({
      label: `${rest.length} others`,
      share: Math.min(
        1,
        rest.reduce((sum, bucket) => sum + bucket.share, 0),
      ),
      detail: "",
    });
  }
  const summary = segments.map((segment) => `${segment.label} ${Math.round(segment.share * 100)}%`).join(", ");
  return { summary, segments };
}

export const headName = (head: Head) => t(`processActivity.head.${head.head}`);

/** `3 h 4 min`, `4 min` or `20 s`. */
export function uptime(seconds: number): string {
  const whole = Math.floor(seconds);
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor((whole % 3600) / 60);
  if (hours) return `${hours} h ${minutes} min`;
  return minutes ? `${minutes} min` : `${whole} s`;
}

export const megabytes = (value: number) => `${Math.round(value)} MB`;
