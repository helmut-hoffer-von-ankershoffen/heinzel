// What hz sends of a native widget, read part by part (ADR 0249): a finished tree, checked by hz. The page trusts none of
// it blindly: words stay text, a colour is one of the roles or two hex values, and everything else is left out.
export type Node = { [name: string]: unknown };

const ROLES: Record<string, string> = {
  ink: "var(--color-foreground)",
  quiet: "var(--color-muted-foreground)",
  accent: "var(--color-primary)",
  good: "var(--color-ok)",
  warn: "var(--color-warn)",
  bad: "var(--color-bad)",
  card: "var(--color-muted)",
};
const HEX = /^#[0-9a-f]{6}$/i;

export const isNode = (value: unknown): value is Node =>
  typeof value === "object" && value !== null && !Array.isArray(value);
export const nodes = (value: unknown): Node[] => (Array.isArray(value) ? value.filter(isNode) : []);
export const text = (value: unknown): string => (typeof value === "string" ? value : "");
export const number = (value: unknown): number | undefined =>
  typeof value === "number" && Number.isFinite(value) ? value : undefined;

/** A role, or a pair of hex values; anything else is none. */
export function colour(value: unknown, dark: boolean): string | undefined {
  if (typeof value === "string") return Object.hasOwn(ROLES, value) ? ROLES[value] : undefined;
  if (!isNode(value)) return undefined;
  const chosen = text(dark ? (value.dark ?? value.light) : value.light);
  return HEX.test(chosen) ? chosen : undefined;
}

/** The colour behind a part; of a gradient its first one. */
export const ground = (value: unknown, dark: boolean): string | undefined =>
  isNode(value) && Array.isArray(value.colors) ? colour(value.colors[0], dark) : colour(value, dark);

/** The number as the devices write it. */
export function figure(node: Node): string {
  const value = number(node.value);
  if (value === undefined) return text(node.else) || "–";
  const digits = number(node.digits);
  return value.toLocaleString(undefined, {
    minimumFractionDigits: digits ?? 0,
    maximumFractionDigits: digits ?? 2,
  });
}

export type Point = { at: string; value: number | null };
/** The points of one line of a chart; a gap stays a gap. */
export const pointsOf = (series: Node): Point[] =>
  (Array.isArray(series.points) ? series.points : [])
    .filter((each): each is unknown[] => Array.isArray(each))
    .map(([at, value]) => ({ at: String(at ?? ""), value: number(value) ?? null }));

/** How high a value stands between the ends of a chart, 0 to 1. */
export function scale(chart: Node, all: Point[]): (value: number) => number {
  const values = all.flatMap(({ value }) => (value === null ? [] : [value]));
  const goal = number(chart.goal);
  const low = number(chart.low) ?? Math.min(0, ...values);
  const high = number(chart.high) ?? Math.max(...values, goal ?? low + 1, low + 1);
  return (value) => Math.min(1, Math.max(0, (value - low) / (high - low || 1)));
}
