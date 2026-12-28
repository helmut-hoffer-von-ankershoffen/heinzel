// One size of a native widget, drawn for a look at it (ADR 0249): the same tree that a device gets. Nothing in it can be
// pressed here, no address is loaded, and every word stays a word.
import {
  Bell,
  Calendar,
  Check,
  CircleDot,
  CirclePlus,
  Clock,
  Cloud,
  Droplet,
  Flame,
  Footprints,
  GitMerge,
  Heart,
  type LucideIcon,
  Mail,
  Minus,
  Moon,
  Plane,
  Plus,
  RotateCw,
  Star,
  Sun,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { type CSSProperties, createContext, Fragment, useContext, useSyncExternalStore } from "react";
import { useNow } from "@/components/Contributions";
import { left } from "./left";
import { colour, figure, ground, type Node, nodes, number, pointsOf, scale, text } from "./nativeTree";

export const ROOMS = {
  small: [158, 158],
  medium: [338, 158],
  large: [338, 354],
  extraLarge: [700, 338],
  circular: [72, 72],
  rectangular: [160, 72],
  inline: [234, 26],
} as const;
export type Face = keyof typeof ROOMS;
const LOCK: ReadonlySet<Face> = new Set(["circular", "rectangular", "inline"]);
const LETTERS: Record<string, number> = { hero: 40, title: 20, body: 15, note: 13, small: 11 };
const LOCK_LETTERS: Record<string, number> = { hero: 26, title: 16, body: 13, note: 12, small: 12 };
const WEIGHTS: Record<string, number> = { regular: 400, medium: 500, bold: 700 };
const SIDES: Record<string, CSSProperties["alignItems"]> = { start: "flex-start", center: "center", end: "flex-end" };

/** The page has signs of its own for the most used ones; any other is a dot here and right on the device. */
const ICONS: [begins: string, icon: LucideIcon][] = [
  ["plus.circle", CirclePlus],
  ["plus", Plus],
  ["minus", Minus],
  ["drop", Droplet],
  ["checkmark", Check],
  ["airplane", Plane],
  ["arrow.triangle.merge", GitMerge],
  ["arrow.clockwise", RotateCw],
  ["calendar", Calendar],
  ["clock", Clock],
  ["cloud", Cloud],
  ["envelope", Mail],
  ["bell", Bell],
  ["figure", Footprints],
  ["flame", Flame],
  ["heart", Heart],
  ["star", Star],
  ["sun", Sun],
  ["moon", Moon],
];

const isDark = () => document.documentElement.classList.contains("dark");
const onTheme = (changed: () => void) => {
  const watch = new MutationObserver(changed);
  watch.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => watch.disconnect();
};

type Look = { dark: boolean; lock: boolean; pictures: Record<string, string> };
const Around = createContext<Look>({ dark: false, lock: false, pictures: {} });

function style(node: Node, dark: boolean): CSSProperties {
  const [pad, corner, wide, tall] = [node.pad, node.corner, node.wide, node.tall].map(number);
  return {
    color: colour(node.color, dark),
    background: ground(node.ground, dark),
    padding: pad,
    borderRadius: corner,
    width: wide,
    height: tall,
    flexShrink: wide || tall ? 0 : undefined,
    flexGrow: node.grow === true ? 1 : undefined,
    fontWeight: WEIGHTS[text(node.weight)],
    opacity: 1 - Math.min(0.6, number(node.dim) ?? 0),
    minWidth: 0,
    minHeight: 0,
  };
}

function Words({ node, words, kind: usual = "body" }: { node: Node; words: string; kind?: string }) {
  const { dark, lock } = useContext(Around);
  const letters = lock ? LOCK_LETTERS : LETTERS;
  const kind = text(node.role) || usual;
  const lines = number(node.lines) ?? 1;
  return (
    <span
      style={{
        ...style(node, dark),
        fontSize: letters[kind] ?? 15,
        lineHeight: 1.2,
        fontWeight: WEIGHTS[text(node.weight)] ?? (kind === "hero" || kind === "title" ? 600 : 400),
        fontVariantNumeric: "tabular-nums",
        display: "-webkit-box",
        WebkitLineClamp: lines,
        WebkitBoxOrient: "vertical",
        overflow: "hidden",
        overflowWrap: "anywhere",
      }}
    >
      {words}
    </span>
  );
}

function Ticking({ node }: { node: Node }) {
  const now = useNow();
  const at = new Date(text(node.at));
  if (Number.isNaN(at.getTime())) return null;
  const kind = text(node.shows);
  const words =
    kind === "time"
      ? at.toLocaleTimeString(undefined, { timeStyle: "short" })
      : kind === "date"
        ? at.toLocaleDateString(undefined, { dateStyle: "medium" })
        : at > now
          ? left(at.toISOString(), now)
          : left(new Date(2 * now.getTime() - at.getTime()).toISOString(), now);
  return <Words node={node} words={words} />;
}

function Ring({ part, arc, stroke }: { part: number; arc: boolean; stroke: string }) {
  const whole = arc ? 0.75 : 1;
  const turn = arc ? 135 : -90;
  const ring = (share: number, colours: string) => (
    <circle
      cx="20"
      cy="20"
      r="17"
      fill="none"
      stroke={colours}
      strokeWidth="5"
      strokeLinecap="round"
      pathLength={1}
      strokeDasharray={`${share * whole} 1`}
      transform={`rotate(${turn} 20 20)`}
    />
  );
  return (
    <svg viewBox="0 0 40 40" className="size-full" aria-hidden>
      {ring(1, "var(--color-muted)")}
      {part > 0 && ring(part, stroke)}
    </svg>
  );
}

function Filled({ node, part, form }: { node: Node; part: number; form: string }) {
  const { dark } = useContext(Around);
  const stroke = colour(node.color, dark) ?? "var(--color-primary)";
  const label = text(node.label);
  if (form === "ring" || form === "arc")
    return (
      <div style={{ ...style(node, dark), position: "relative", aspectRatio: "1", maxHeight: "100%" }}>
        <Ring part={part} arc={form === "arc"} stroke={stroke} />
        {label && (
          <span className="absolute inset-0 flex items-center justify-center text-[11px] text-foreground">{label}</span>
        )}
      </div>
    );
  return (
    <div style={{ ...style(node, dark), height: 8, borderRadius: 4, background: "var(--color-muted)" }}>
      <div style={{ width: `${part * 100}%`, height: "100%", borderRadius: 4, background: stroke }} />
    </div>
  );
}

function Fills({ node }: { node: Node }) {
  const now = useNow(60_000).getTime();
  const [from, until] = [Date.parse(text(node.from)), Date.parse(text(node.until))];
  const part = until > from ? Math.min(1, Math.max(0, (now - from) / (until - from))) : 0;
  return <Filled node={node} part={part} form={text(node.form) || "bar"} />;
}

const SERIES = ["accent", "good", "warn", "quiet", "bad"];

function Chart({ node }: { node: Node }) {
  const { dark } = useContext(Around);
  const all = nodes(node.series).map((each) => ({ each, points: pointsOf(each) }));
  const longest = all.reduce((most, { points }) => (points.length > most.length ? points : most), all[0]?.points ?? []);
  const at = scale(
    node,
    all.flatMap(({ points }) => points),
  );
  const form = text(node.form) || "bars";
  const step = 100 / Math.max(1, longest.length);
  const goal = number(node.goal);
  return (
    <div style={{ ...style(node, dark), display: "flex", flexDirection: "column", minHeight: 16 }}>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="min-h-0 w-full flex-1" aria-hidden>
        {all.map(({ each, points }, row) => {
          const fill = colour(each.color, dark) ?? colour(SERIES[row % SERIES.length], dark);
          const spots = points.map(({ value }, spot) =>
            value === null ? null : { x: (spot + 0.5) * step, y: 100 - at(value) * 98, spot },
          );
          const there = spots.filter((spot) => spot !== null);
          const key = `${row} ${text(each.name)}`;
          if (form === "bars") {
            const wide = (step * 0.7) / all.length;
            return there.map(({ x, y, spot }) => (
              <rect
                key={`${key} ${spot}`}
                x={x - step * 0.35 + row * wide}
                y={y}
                width={wide}
                height={100 - y}
                fill={fill}
              />
            ));
          }
          if (form === "dots")
            return there.map(({ x, y, spot }) => (
              <ellipse key={`${key} ${spot}`} cx={x} cy={y} rx="1.4" ry="3" fill={fill} />
            ));
          const line = spots.map((spot, place) =>
            spot ? `${place && spots[place - 1] ? "L" : "M"}${spot.x} ${spot.y}` : "",
          );
          const [first, last] = [there[0], there.at(-1)];
          return (
            <Fragment key={key}>
              {form === "area" && first && last && (
                <path
                  d={`M${first.x} 100 ${there.map(({ x, y }) => `L${x} ${y}`).join(" ")} L${last.x} 100Z`}
                  fill={fill}
                  opacity="0.25"
                />
              )}
              <path d={line.join(" ")} fill="none" stroke={fill} strokeWidth="2" vectorEffect="non-scaling-stroke" />
            </Fragment>
          );
        })}
        {goal !== undefined && (
          <line
            x1="0"
            x2="100"
            y1={100 - at(goal) * 98}
            y2={100 - at(goal) * 98}
            stroke="var(--color-muted-foreground)"
            strokeDasharray="3 3"
            vectorEffect="non-scaling-stroke"
          />
        )}
      </svg>
      {(node.axes === "x" || node.axes === "xy") && longest.length > 0 && (
        <div className="flex justify-between text-[10px] leading-tight text-muted-foreground">
          <span>{longest[0]?.at}</span>
          {longest.length > 1 && <span>{longest.at(-1)?.at}</span>}
        </div>
      )}
    </div>
  );
}

function Days({ node }: { node: Node }) {
  const { dark } = useContext(Around);
  const values = Array.isArray(node.values) ? node.values : [];
  const rows = number(node.rows) ?? Math.ceil(values.length / (number(node.columns) ?? 7));
  const fill = colour(node.color, dark) ?? "var(--color-primary)";
  return (
    <div
      style={{
        ...style(node, dark),
        display: "grid",
        gridAutoFlow: "column",
        gridTemplateRows: `repeat(${rows}, minmax(0, 1fr))`,
        gap: 2,
        maxHeight: "100%",
      }}
    >
      {values.map((value, spot) => (
        <span
          // biome-ignore lint/suspicious/noArrayIndexKey: a day is its place in the row
          key={spot}
          style={{
            borderRadius: 2,
            background: number(value) ? fill : "var(--color-muted)",
            opacity: number(value) ? 0.3 + 0.7 * (number(value) ?? 0) : 1,
          }}
        />
      ))}
    </div>
  );
}

function Icon({ node }: { node: Node }) {
  const { dark, lock } = useContext(Around);
  const name = text(node.name);
  const Sign = ICONS.find(([begins]) => name.startsWith(begins))?.[1] ?? CircleDot;
  const size = (lock ? LOCK_LETTERS : LETTERS)[text(node.role) || "body"] ?? 15;
  return (
    <Sign aria-hidden data-icon={name} style={{ ...style(node, dark), flexShrink: 0 }} width={size} height={size} />
  );
}

function Picture({ node }: { node: Node }) {
  const { dark, pictures } = useContext(Around);
  const known = pictures[text(node.id)];
  const words = text(node.words);
  if (!known)
    return (
      <div style={{ ...style(node, dark), background: "var(--color-muted)" }} className="flex items-center p-1 text-xs">
        {words}
      </div>
    );
  return (
    <img
      src={`data:image/jpeg;base64,${known}`}
      alt={words}
      style={{
        ...style(node, dark),
        objectFit: node.fit === "whole" ? "contain" : "cover",
        width: "100%",
        height: "100%",
      }}
    />
  );
}

const CORNERS: Record<string, string> = {
  start: "center start",
  end: "center end",
  top: "start center",
  bottom: "end center",
  topStart: "start start",
  topEnd: "start end",
  bottomStart: "end start",
  bottomEnd: "end end",
};

function Parts({ of }: { of: unknown }) {
  // biome-ignore lint/suspicious/noArrayIndexKey: a finished tree, drawn anew as a whole
  return nodes(of).map((each, place) => <Part key={place} node={each} />);
}

function Part({ node }: { node: Node }) {
  const { dark } = useContext(Around);
  const base = style(node, dark);
  const gap = number(node.gap) ?? 6;
  switch (node.is) {
    case "column":
    case "button":
    case "link":
      return (
        <div
          style={{
            ...base,
            display: "flex",
            flexDirection: node.is === "column" ? "column" : "row",
            gap,
            alignItems: node.is === "column" ? (SIDES[text(node.align)] ?? "stretch") : "center",
          }}
        >
          <Parts of={node.parts} />
        </div>
      );
    case "row":
      return (
        <div style={{ ...base, display: "flex", gap, alignItems: SIDES[text(node.align)] ?? "center" }}>
          <Parts of={node.parts} />
        </div>
      );
    case "layers":
      return (
        <div
          style={{ ...base, display: "grid", placeItems: CORNERS[text(node.align)] ?? "center", overflow: "hidden" }}
        >
          {nodes(node.parts).map((each, place) => (
            <div
              // biome-ignore lint/suspicious/noArrayIndexKey: a finished tree, drawn anew as a whole
              key={place}
              className="flex max-h-full min-h-0 min-w-0 max-w-full"
              style={{ gridArea: "1 / 1", ...(each.grow === true && { width: "100%", height: "100%" }) }}
            >
              <Part node={each} />
            </div>
          ))}
        </div>
      );
    case "grid":
      return (
        <div
          style={{
            ...base,
            display: "grid",
            gap,
            gridTemplateColumns: `repeat(${number(node.columns) ?? 2}, minmax(0, 1fr))`,
          }}
        >
          <Parts of={node.parts} />
        </div>
      );
    case "list":
      return (
        <div style={{ ...base, display: "flex", flexDirection: "column", gap, overflow: "hidden" }}>
          <Parts of={node.rows} />
          {(number(node.more) ?? 0) > 0 && (
            <span className="text-[11px] text-muted-foreground">+{number(node.more)}</span>
          )}
        </div>
      );
    case "space":
      return <span style={{ flex: node.size ? `0 0 ${number(node.size)}px` : "1 1 0" }} />;
    case "rule":
      return <hr style={{ ...base, width: "100%" }} className="border-border" />;
    case "text":
      return <Words node={node} words={text(node.words)} />;
    case "number": {
      const Turn = node.change === "up" ? TrendingUp : node.change === "down" ? TrendingDown : null;
      const whole = [figure(node), text(node.unit)].filter(Boolean).join(" ");
      return Turn ? (
        <span className="flex min-w-0 items-center gap-1">
          <Words node={node} words={whole} kind="title" />
          <Turn aria-hidden className="size-3.5 shrink-0" />
        </span>
      ) : (
        <Words node={node} words={whole} kind="title" />
      );
    }
    case "clock":
      return <Ticking node={node} />;
    case "icon":
      return <Icon node={node} />;
    case "gauge": {
      const [low, high] = [number(node.low) ?? 0, number(node.high) ?? 1];
      const part = Math.min(1, Math.max(0, ((number(node.value) ?? low) - low) / (high - low || 1)));
      return <Filled node={node} part={part} form={text(node.form) || "ring"} />;
    }
    case "wave":
      return <Filled node={node} part={number(node.level) ?? 0} form="bar" />;
    case "progress":
      return <Fills node={node} />;
    case "chart":
      return <Chart node={node} />;
    case "days":
      return <Days node={node} />;
    case "picture":
      return <Picture node={node} />;
    case "shape":
      return (
        <span
          style={{
            ...base,
            background: base.color ?? base.background ?? "var(--color-muted)",
            borderRadius: node.form === "box" ? (base.borderRadius ?? 0) : node.form === "round" ? 8 : 999,
          }}
        />
      );
    default:
      return text(node.else) ? <Words node={{}} words={text(node.else)} /> : null;
  }
}

export function NativeFace({
  size,
  face,
  label,
  pictures = {},
}: {
  size: Face;
  face: Node;
  label: string;
  pictures?: Record<string, string>;
}) {
  const dark = useSyncExternalStore(onTheme, isDark);
  const [wide, tall] = ROOMS[size];
  const lock = LOCK.has(size);
  const root = nodes([face.root])[0];
  if (!root) return null;
  return (
    <div
      role="img"
      aria-label={label}
      data-face={size}
      className="shrink-0 overflow-hidden border border-border bg-card text-foreground"
      style={{
        width: wide,
        height: tall,
        borderRadius: size === "circular" ? 999 : lock ? 12 : 22,
        padding: lock ? 6 : 16,
        background: ground(face.ground, dark),
      }}
    >
      <div className="flex size-full min-h-0 min-w-0 flex-col *:min-h-0 *:max-h-full *:flex-1">
        <Around value={{ dark, lock, pictures }}>
          <Part node={root} />
        </Around>
      </div>
    </div>
  );
}
