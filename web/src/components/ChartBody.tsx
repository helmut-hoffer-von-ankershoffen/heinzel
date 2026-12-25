// A chart a module describes as data (ChartWidget): a line, optional bars (0 to 1), a range band and a now marker,
// drawn as one static SVG in the app's colour tokens (light and dark follow the tokens), or heat strips in place of
// the line. Nothing animates, so prefers-reduced-motion needs nothing. It is an image with the title as its name and
// `summary` as its description. The sparkline of a graphic widget's row is drawn here too.
import { useId } from "react";
import type { components } from "@/api/schema";
import { AboutHead } from "@/components/AboutNumbers";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

export type ChartData = components["schemas"]["ChartWidget"];
export type SparkData = components["schemas"]["Sparkline"];
type Strip = NonNullable<ChartData["strips"]>[number];

const W = 240;
const H = 96;
const PAD = { left: 4, right: 4, top: 6, bottom: 4 };
const LINE: Record<ChartData["tone"], string> = {
  neutral: "stroke-primary text-primary",
  ok: "stroke-ok text-ok",
  warn: "stroke-warn text-warn",
  bad: "stroke-bad text-bad",
};

/** A short axis label: the clock time of an ISO timestamp, else the label itself. */
export function axisLabel(at: string): string {
  const match = /^\d{4}-\d{2}-\d{2}[T ](\d{2}:\d{2})/.exec(at);
  return match ? (match[1] as string) : at;
}

const round = (n: number) => Math.round(n * 10) / 10;
const known = (values: readonly (number | null)[]) => values.filter((value): value is number => value !== null);

/** The stretches of a line between its gaps, as `x,y` pairs; a lone value is doubled so it still shows as a dot. */
function stretches(values: readonly (number | null)[], x: (i: number) => number, y: (value: number) => number) {
  const found: string[][] = [[]];
  values.forEach((value, i) => {
    if (value === null) found.push([]);
    else found.at(-1)?.push(`${round(x(i))},${round(y(value))}`);
  });
  return found
    .filter((points) => points.length)
    .map((points) => (points.length === 1 ? [points[0], points[0]] : points).join(" "));
}

/** A small line without axes and a dot on its latest value; the summary is its text alternative. */
export function Sparkline({ spark }: Readonly<{ spark: SparkData }>) {
  const values = known(spark.values);
  const low = spark.scale?.low ?? Math.min(...values);
  const high = spark.scale?.high ?? Math.max(...values);
  const x = (i: number) => (spark.values.length > 1 ? 2 + (96 * i) / (spark.values.length - 1) : 98);
  const y = (value: number) => 3 + 18 * (1 - Math.min(1, Math.max(0, (value - low) / (high - low || 1))));
  const last = spark.values.findLastIndex((value) => value !== null);
  const dot = last < 0 ? null : `${round(x(last))},${round(y(spark.values[last] as number))}`;
  return (
    <svg
      viewBox="0 0 100 24"
      preserveAspectRatio="none"
      role="img"
      aria-label={spark.summary}
      className="mt-1 h-6 w-full fill-none stroke-primary"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <title>{spark.summary}</title>
      {stretches(spark.values, x, y).map((points) => (
        <polyline key={points} points={points} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
      ))}
      {dot && (
        // A zero-length line with a round cap stays a circle however the box is stretched.
        <path
          data-now=""
          d={`M${dot}h0`}
          strokeWidth={5}
          vectorEffect="non-scaling-stroke"
          className="stroke-foreground"
        />
      )}
    </svg>
  );
}

const LEVELS = 5;
const percent = (value: number | null | undefined) =>
  value === null || value === undefined ? t("contrib.chart.gap") : `${Math.round(value * 100)}%`;
/** Rows above which each one is thinner and unlabelled, so 64 cores still fit a card. */
const LABELLED_ROWS = 16;

/** One row per thing, time across. A cell's height and darkness both grow with its value, never colour alone. */
function HeatStrips({ strips, titleId, descId }: Readonly<{ strips: Strip[]; titleId: string; descId: string }>) {
  const labelled = strips.length <= LABELLED_ROWS;
  return (
    <div role="img" aria-labelledby={titleId} aria-describedby={descId} className="flex flex-col gap-px">
      {strips.map((strip) => (
        <div key={strip.label} data-strip={strip.label} title={strip.label} className="flex items-center gap-1.5">
          {labelled && <span className="w-14 shrink-0 truncate text-xs text-muted-foreground">{strip.label}</span>}
          <svg
            aria-hidden="true"
            viewBox={`0 0 ${strip.values.length} ${LEVELS}`}
            preserveAspectRatio="none"
            className={cn("min-w-0 flex-1 rounded-sm bg-muted fill-current", labelled ? "h-3" : "h-1.5")}
          >
            {strip.values.map((value, i) => {
              if (value === null) return null;
              const level = Math.max(1, Math.ceil(value * LEVELS));
              return (
                <rect
                  // biome-ignore lint/suspicious/noArrayIndexKey: a cell is its place on the time axis
                  key={i}
                  data-level={level}
                  x={i}
                  y={LEVELS - level}
                  width={1}
                  height={level}
                  opacity={0.25 + (0.75 * level) / LEVELS}
                />
              );
            })}
          </svg>
          {labelled && (
            <span className="w-9 shrink-0 text-right text-xs tabular-nums text-muted-foreground">
              {percent(strip.values.at(-1))}
            </span>
          )}
        </div>
      ))}
    </div>
  );
}

export function ChartBody({ widget }: Readonly<{ widget: ChartData }>) {
  const id = useId();
  const { series, bars, range, now, strips } = widget;
  const values = known(series.map((point) => point.value));
  const low = Math.min(...values, range?.low ?? Infinity);
  const high = Math.max(...values, range?.high ?? -Infinity);
  const span = high - low || 1;
  const innerW = W - PAD.left - PAD.right;
  const innerH = H - PAD.top - PAD.bottom;
  const x = (i: number) => PAD.left + (innerW * i) / (series.length - 1);
  const y = (value: number) => PAD.top + innerH * (1 - (value - low) / span);
  const lines = stretches(
    series.map((point) => point.value),
    x,
    y,
  );
  const barWidth = Math.max(2, (innerW / series.length) * 0.6);
  const nowIndex = now === undefined || now === null ? -1 : series.findIndex((point) => point.at === now);
  const ticks = [...new Set([0, Math.floor((series.length - 1) / 2), series.length - 1])];
  const fmt = (value: number | null) => (value === null ? t("contrib.chart.gap") : `${round(value)}`);
  const unit = widget.unit ? ` ${widget.unit}` : "";
  const extent = `${t("contrib.chart.span", { low: fmt(low), high: fmt(high) })}${unit}`;
  const axis = (
    <div aria-hidden className="flex justify-between text-xs tabular-nums text-muted-foreground">
      {ticks.map((i) => (
        <span key={i}>{axisLabel((series[i] as { at: string }).at)}</span>
      ))}
    </div>
  );
  if (strips) {
    const first = strips[0]?.label ?? "";
    const last = strips.at(-1)?.label ?? "";
    return (
      <figure className={cn("flex flex-col gap-1", LINE[widget.tone])}>
        <AboutHead about={widget.about}>
          <h3 id={`${id}-t`} data-widget-head="" className="text-xs text-muted-foreground">
            {widget.title}
          </h3>
        </AboutHead>
        <p id={`${id}-d`} className="text-xs text-foreground">
          {widget.summary}
        </p>
        <HeatStrips strips={strips} titleId={`${id}-t`} descId={`${id}-d`} />
        {axis}
        <table className="sr-only">
          <caption>{widget.title}</caption>
          <thead>
            <tr>
              <th scope="col">{t("contrib.chart.row")}</th>
              <th scope="col">{t("contrib.chart.latest")}</th>
              <th scope="col">{t("contrib.chart.highest")}</th>
            </tr>
          </thead>
          <tbody>
            {strips.map((strip) => (
              <tr key={strip.label}>
                <th scope="row">{strip.label}</th>
                <td>{percent(strip.values.at(-1))}</td>
                <td>{percent(known(strip.values).length ? Math.max(...known(strip.values)) : null)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <figcaption className="text-xs text-muted-foreground">
          {[strips.length > LABELLED_ROWS ? t("contrib.chart.order", { first, last }) : "", t("contrib.chart.heat")]
            .filter(Boolean)
            .join(" · ")}
        </figcaption>
      </figure>
    );
  }
  return (
    <figure className="flex flex-col gap-1">
      <AboutHead about={widget.about}>
        <h3 data-widget-head="" className="text-xs text-muted-foreground">
          {widget.title}
        </h3>
      </AboutHead>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-labelledby={`${id}-t`}
        aria-describedby={`${id}-d`}
        className={cn("w-full", LINE[widget.tone])}
      >
        <title id={`${id}-t`}>{widget.title}</title>
        <desc id={`${id}-d`}>{widget.summary}</desc>
        {range && (
          <rect
            x={PAD.left}
            y={round(y(range.high))}
            width={innerW}
            height={round(Math.max(1, y(range.low) - y(range.high)))}
            className="fill-current stroke-none opacity-10"
          />
        )}
        {range && (
          <g className="stroke-muted-foreground" strokeWidth={1} strokeDasharray="2 2">
            <line x1={PAD.left} x2={W - PAD.right} y1={round(y(range.high))} y2={round(y(range.high))} />
            <line x1={PAD.left} x2={W - PAD.right} y1={round(y(range.low))} y2={round(y(range.low))} />
          </g>
        )}
        <line x1={PAD.left} x2={W - PAD.right} y1={H - PAD.bottom} y2={H - PAD.bottom} className="stroke-border" />
        {bars?.map((bar, i) => (
          <rect
            key={series[i]?.at ?? i}
            x={round(x(i) - barWidth / 2)}
            y={round(H - PAD.bottom - bar * innerH * 0.5)}
            width={round(barWidth)}
            height={round(bar * innerH * 0.5)}
            className="fill-muted-foreground stroke-none opacity-70"
          />
        ))}
        {lines.map((points) => (
          <polyline
            key={points}
            points={points}
            fill="none"
            strokeWidth={2}
            strokeLinejoin="round"
            strokeLinecap="round"
          />
        ))}
        {nowIndex >= 0 && (
          <line
            x1={round(x(nowIndex))}
            x2={round(x(nowIndex))}
            y1={PAD.top}
            y2={H - PAD.bottom}
            strokeWidth={1}
            strokeDasharray="3 2"
            className="stroke-foreground"
          />
        )}
      </svg>
      {axis}
      <table className="sr-only">
        <caption>{widget.title}</caption>
        <thead>
          <tr>
            <th scope="col">{t("contrib.chart.time")}</th>
            <th scope="col">{widget.unit || t("contrib.chart.value")}</th>
            {bars && <th scope="col">{widget.bars_label || t("contrib.chart.share")}</th>}
          </tr>
        </thead>
        <tbody>
          {series.map((point, i) => (
            <tr key={point.at}>
              <th scope="row">{axisLabel(point.at)}</th>
              <td>{fmt(point.value)}</td>
              {bars && <td>{Math.round((bars[i] ?? 0) * 100)}%</td>}
            </tr>
          ))}
        </tbody>
      </table>
      <figcaption className="text-xs tabular-nums text-muted-foreground">
        {[extent, widget.bars_label].filter(Boolean).join(" · ")}
      </figcaption>
    </figure>
  );
}
