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

/** A job's id as words: `org:calendar-reminders` as `Calendar reminders`, `calendar:sync` as `Calendar sync`. */
export function readable(name: string): string {
  const at = name.lastIndexOf(":");
  const module = at < 0 ? "" : name.slice(0, at);
  const words = name
    .slice(at + 1)
    .split(/[-_\s]+/)
    .filter(Boolean);
  if (words.length === 1 && module) words.unshift(module.split(".").pop() ?? module);
  const text = words.join(" ");
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : name;
}

/** The whole name a legend shows for a bucket, and what kind of work it is (as the Today card says it). */
export function legendWords(bucket: Bucket): [string, string | null] {
  switch (bucket.kind) {
    case "job":
      return [readable(bucket.name), t("processActivity.kind.job")];
    case "library":
      return [bucket.name.replace(/^library /, ""), t("processActivity.kind.library")];
    case "native":
      return [t("processActivity.kind.nativeName"), t("processActivity.kind.native")];
    case "connector":
    case "internal":
      return [bucket.name, bucket.plugin ?? t(`processActivity.kind.${bucket.kind}`)];
    case "operation":
      return [bucket.name, t("processActivity.kind.operation")];
    default:
      return [bucket.name, null];
  }
}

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
    let [label, detail] = legendWords(bucket);
    if (seen.has(label)) label = `${label} (${bucket.kind})`;
    seen.add(label);
    return { label, share: bucket.share, detail };
  });
  if (rest.length > 0) {
    segments.push({
      label: `${rest.length} others`,
      share: Math.min(
        1,
        rest.reduce((sum, bucket) => sum + bucket.share, 0),
      ),
      detail: t("processActivity.kind.rest"),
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
