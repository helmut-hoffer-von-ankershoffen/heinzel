// Lines, areas, bars and shares, in the look of the curve and the bars in an answer (web/src/chat/answer/Widgets.tsx).
import { atWidth, draw, fresh, make, type State } from "./dom";
import { type Cell, listed, numeric, placeOf, type Rows } from "./rows";
import { labelsOf, numberOf, numeral, say } from "./words";

export type Kind = "line" | "bar" | "area" | "share";
type Series = { name: string; values: (number | null)[] };
type Read = {
  title: string;
  unit: string;
  goal: number | null;
  short: string[];
  long: string[];
  timed: boolean;
  running: number;
  series: Series[];
};

const COLOURS = 5;
/** So many bars below each other before the rest waits behind a button. */
const MOST_BARS = 12;
const colour = (at: number) => `var(--series-${(at % COLOURS) + 1})`;

/** The columns a chart needs, or the name of the one that is not there. */
export function readChart(part: Element, rows: Rows): Read | string {
  const column = (at: number) => rows.rows.map((row) => row[at] ?? null);
  const numbers = rows.columns.map((_, at) => numeric(column(at)));
  const across = listed(part.getAttribute("x"), rows)[0]?.name;
  if (across && placeOf(rows, across) < 0) return across;
  const words = numbers.indexOf(false);
  const x = across ? placeOf(rows, across) : words >= 0 ? words : rows.columns.length > 1 ? 0 : -1;
  const named = listed(part.getAttribute("y") ?? part.getAttribute("column"), rows);
  const missing = named.find(({ name }) => placeOf(rows, name) < 0);
  if (missing) return missing.name;
  const titles = listed(part.getAttribute("series"));
  const ys =
    named.length > 0
      ? named.map(({ name, title }) => ({ at: placeOf(rows, name), title }))
      : rows.columns.flatMap((title, at) => (at !== x && numbers[at] ? [{ at, title }] : []));
  const labels = labelsOf(x < 0 ? rows.rows.map((_, at) => at + 1) : column(x));
  const running = placeOf(rows, "running");
  const goal = numberOf(part.getAttribute("goal") ?? "");
  return {
    title: part.getAttribute("title") ?? part.getAttribute("label") ?? "",
    unit: part.getAttribute("unit") ?? "",
    goal: Number.isFinite(goal) ? goal : null,
    ...labels,
    running: running < 0 ? -1 : rows.rows.findIndex((row) => isTrue(row[running])),
    series: ys.map(({ at, title }, place) => ({
      name: titles[place]?.name ?? title,
      values: column(at).map((value) => {
        const number = numberOf(value);
        return Number.isFinite(number) ? number : null;
      }),
    })),
  };
}
const isTrue = (value: Cell | undefined) => value === "true" || value === 1;

const known = (values: readonly (number | null)[]) => values.filter((value) => value !== null);
const extremes = (values: number[]): [number, number] => [
  values.reduce((low, one) => Math.min(low, one), Number.POSITIVE_INFINITY),
  values.reduce((high, one) => Math.max(high, one), Number.NEGATIVE_INFINITY),
];

/** The chart in words, for whoever does not see it. */
function inWords({ series, long, unit }: Read): string {
  return series
    .map(({ name, values }) => {
      const all = known(values);
      const [low, high] = extremes(all);
      const range = all.length > 1 ? `${say("lowHigh", { low: numeral(low, unit), high: numeral(high, unit) })} ` : "";
      const points = long.slice(0, 40).map((at, place) => {
        const value = values[place];
        return `${at}: ${value === null || value === undefined ? say("missing") : numeral(value, unit)}`;
      });
      return `${series.length > 1 && name ? `${name}. ` : ""}${range}${points.join(", ")}`;
    })
    .join(" ");
}

const titled = (title: string, id: string) => (title ? make("h3", { class: "hz-title", id }, title) : null);
const legend = (series: readonly Series[]) =>
  series.length > 1 &&
  make(
    "ul",
    { class: "hz-legend" },
    ...series.map(({ name }, at) =>
      make("li", {}, make("i", { style: `background:${colour(at)}`, "aria-hidden": "true" }), name),
    ),
  );

/** Puts something over its point, in percent of the width, and never beyond either end of the drawing. */
function over(element: HTMLElement, percent: number): void {
  const [room, own] = [element.offsetParent?.clientWidth ?? 0, element.offsetWidth];
  const left = Math.max(0, Math.min(room - own, (room * percent) / 100 - own / 2));
  element.style.left = room > 0 ? `${left.toFixed(1)}px` : `${percent.toFixed(2)}%`;
}

export function chart(host: HTMLElement, part: Element, rows: Rows, state: State): string | null {
  const kind = kindOf(part.getAttribute("kind"));
  const read = readChart(part, rows);
  if (typeof read === "string") return say("noColumn", { name: read });
  const shown = read.series.filter(({ values }) => known(values).length > 0);
  if (shown.length === 0) {
    host.append(...[titled(read.title, fresh("title"))].filter((one) => one !== null), nothing());
    return null;
  }
  if (kind === "share") share(host, read);
  else if (kind === "bar" && lies(read)) lying(host, read, state);
  else standing(host, read, kind === "bar" ? "bar" : kind === "area" ? "area" : "line");
  return null;
}
export const nothing = () => make("p", { class: "hz-nothing" }, say("none"));
const kindOf = (said: string | null): Kind => {
  const text = (said ?? "").toLowerCase();
  if (/bar|column|balken|säule/.test(text)) return "bar";
  if (/area|fläche/.test(text)) return "area";
  return /share|pie|donut|kreis|torte|anteil/.test(text) ? "share" : "line";
};
/** Names of things lie below each other, so that long ones fit; days and hours stand beside each other. */
const lies = ({ short, timed, series }: Read) =>
  !timed && series.length === 1 && short.length <= 60 && short.some((label) => label.length > 5);

function lying(host: HTMLElement, { title, unit, long, series, running }: Read, state: State) {
  const id = fresh("title");
  const values = series[0]?.values ?? [];
  const [low, high] = extremes(known(values));
  const most = Math.max(Math.abs(low), Math.abs(high)) || 1;
  const line = (at: number) => {
    const value = values[at] ?? null;
    return make(
      "li",
      { class: "hz-bar" },
      make("span", {}, long[at] ?? "", at === running && make("small", {}, ` (${say("running")})`)),
      make("b", {}, value === null ? say("missing") : numeral(value, unit)),
      make(
        "i",
        { "aria-hidden": "true" },
        value !== null &&
          value !== 0 &&
          make("i", {
            class: value < 0 && "hz-minus",
            style: `width:${Math.max(1, (100 * Math.abs(value)) / most).toFixed(1)}%`,
          }),
      ),
    );
  };
  const list = make("ul", { class: "hz-bars", "aria-labelledby": title ? id : null });
  const more = make("button", { type: "button", class: "hz-more", click: () => put(!state.all) });
  const put = (all: boolean) => {
    state.all = all;
    list.replaceChildren(...long.slice(0, all ? long.length : MOST_BARS).map((_, at) => line(at)));
    more.textContent = all ? say("showFewer") : say("showAll", { count: long.length });
  };
  put(state.all === true);
  host.append(...[titled(title, id), list, long.length > MOST_BARS && more].filter((one) => one instanceof Node));
}

const MOST_SHARES = 6;
function share(host: HTMLElement, { title, unit, long, series }: Read) {
  // One value for each name, or, of a table with several numbers in one line, one for each of these.
  const one = series.length > 1 && long.length === 1;
  const all = (
    one
      ? series.map(({ name, values }) => ({ name, value: values[0] ?? 0 }))
      : long.map((name, at) => ({ name, value: series[0]?.values[at] ?? 0 }))
  ).filter(({ value }) => value > 0);
  if (all.length === 0) {
    host.append(...[titled(title, fresh("title")), nothing()].filter((each) => each !== null));
    return;
  }
  const whole = all.reduce((sum, { value }) => sum + value, 0);
  const sorted = all.toSorted((a, b) => b.value - a.value);
  const kept = sorted.length > MOST_SHARES ? sorted.slice(0, MOST_SHARES - 1) : sorted;
  const rest = sorted.slice(kept.length).reduce((sum, { value }) => sum + value, 0);
  const pieces = [
    ...kept.map((piece, at) => ({ ...piece, paint: at < COLOURS ? colour(at) : "var(--quiet)" })),
    ...(rest > 0 ? [{ name: say("others"), value: rest, paint: "var(--quiet)" }] : []),
  ];
  const id = fresh("title");
  const percent = (value: number) => {
    const part = (100 * value) / whole;
    return numeral(part < 1 ? Math.max(0.1, Math.round(part * 10) / 10) : Math.round(part), "%");
  };
  host.append(
    ...[
      titled(title, id),
      make(
        "div",
        { class: "hz-share", "aria-hidden": "true" },
        ...pieces.map(({ value, paint }) => make("i", { style: `flex-grow:${value};background:${paint}` })),
      ),
      make(
        "ul",
        { class: "hz-pieces", "aria-labelledby": title ? id : null },
        ...pieces.map(({ name, value, paint }) =>
          make(
            "li",
            {},
            make("i", { style: `background:${paint}`, "aria-hidden": "true" }),
            make("span", {}, name),
            make("b", {}, percent(value)),
            unit !== "%" && make("small", {}, numeral(value, unit)),
          ),
        ),
      ),
    ].filter((each) => each !== null),
  );
}

/** A line, an area or bars that stand, over a ground of its own: a low value never looks like none. */
function standing(host: HTMLElement, read: Read, kind: "line" | "area" | "bar") {
  const { title, unit, goal, short, long, series, running } = read;
  const many = long.length;
  const single = series.length === 1;
  const every = [...series.flatMap(({ values }) => known(values)), ...(goal === null ? [] : [goal])];
  let [low, high] = extremes(every);
  if (kind !== "line") [low, high] = [Math.min(0, low), Math.max(0, high)];
  const slot = 100 / many;
  const x = (at: number) => (kind === "bar" ? slot * (at + 0.5) : many > 1 ? (100 * at) / (many - 1) : 50);
  const y = (value: number) => (high > low ? 100 * (1 - (value - low) / (high - low)) : 50);
  const said = fresh("said");
  const drawing = draw("svg", { viewBox: "0 0 100 100", preserveAspectRatio: "none", "aria-hidden": "true" });
  if (kind !== "line" && low < 0) drawing.append(across(y(0), "hz-zero"));
  if (goal !== null) drawing.append(across(y(goal), "hz-goal"));
  const dots: HTMLElement[] = [];
  series.forEach(({ values }, place) => {
    const paint = colour(place);
    if (kind === "bar") {
      const wide = (slot * (many > 40 ? 0.9 : 0.72)) / series.length;
      // One shape for all bars of a colour, so that thousands of them stay light.
      const shapes = { full: "", none: "", running: "" };
      values.forEach((value, at) => {
        if (value === null) return;
        const [top, bottom] = [Math.min(y(value), y(0)), Math.max(y(value), y(0))];
        const [left, width] = [x(at) - (wide * series.length) / 2 + wide * place, Math.max(0.05, wide * 0.94)];
        const height = Math.max(1.2, bottom - top);
        const from = value < 0 ? top : bottom - height;
        shapes[at === running ? "running" : value === 0 ? "none" : "full"] +=
          `M${left.toFixed(3)} ${from.toFixed(2)}h${width.toFixed(3)}v${height.toFixed(2)}h-${width.toFixed(3)}z`;
      });
      for (const [name, d] of Object.entries(shapes))
        if (d)
          drawing.append(
            draw("path", {
              d,
              fill: name === "none" ? "var(--quiet)" : paint,
              class: name === "running" ? "hz-running" : null,
            }),
          );
      return;
    }
    // A missing value is a gap in the line and never a zero.
    for (const run of runs(values)) {
      if (run.length === 1) {
        const [at] = run;
        if (at !== undefined && !single) dots.push(dot(x(at), y(values[at] ?? 0), paint));
        if (at !== undefined && single && known(values).length > 2) dots.push(dot(x(at), y(values[at] ?? 0), paint));
        continue;
      }
      const points = run.map((at) => `${x(at).toFixed(2)},${y(values[at] ?? 0).toFixed(2)}`).join(" ");
      if (kind === "area")
        drawing.append(
          draw("polygon", {
            points: `${x(run[0] ?? 0).toFixed(2)},${y(0).toFixed(2)} ${points} ${x(run.at(-1) ?? 0).toFixed(2)},${y(0).toFixed(2)}`,
            fill: paint,
            "fill-opacity": 0.18,
          }),
        );
      drawing.append(draw("polyline", { points, stroke: paint, class: "hz-line" }));
    }
  });
  // The lowest and the highest say at their place what they are; bars that are few say it all.
  const marks: HTMLElement[] = [];
  if (single) {
    const values = series[0]?.values ?? [];
    const all = known(values);
    const [least, most] = extremes(all);
    const few = kind === "bar" && many <= 12;
    const places = few
      ? values.flatMap((value, at) => (value === null ? [] : [at]))
      : [values.indexOf(most), ...(most > least && kind !== "bar" ? [values.indexOf(least)] : [])];
    for (const at of places) {
      const value = values[at];
      if (value === null || value === undefined) continue;
      const above = kind === "bar" ? value >= 0 : value === most;
      if (kind !== "bar") dots.push(dot(x(at), y(value), colour(0)));
      const words = [
        ...(few || many <= 8 ? [] : [make("small", {}, `${short[at]} `)]),
        numeral(value, few ? "" : unit),
      ];
      marks.push(
        make("span", {
          class: above ? "hz-mark hz-above" : "hz-mark",
          style: `top:${y(value).toFixed(2)}%`,
          "data-at": x(at),
        }),
      );
      marks.at(-1)?.append(...words);
    }
  }
  const cursor = make("i", { class: "hz-cursor", hidden: true });
  const tip = make("span", { class: "hz-tip", hidden: true });
  const plot = make("div", { class: "hz-plot" }, make("div", {}, drawing, ...dots, ...marks, cursor), tip);
  const below = make("div", { class: "hz-below", "aria-hidden": "true" });
  const live = make("span", { class: "hz-unseen", role: "status" });
  const figure = make(
    "div",
    { class: "hz-figure", role: "group", tabindex: 0, "aria-label": title || say("chart"), "aria-describedby": said },
    plot,
    below,
  );
  const nameWidth = Math.max(...short.map((label) => label.length)) * 6.6 + 14;
  const settle = (inside: Element) => {
    for (const one of inside.querySelectorAll<HTMLElement>("[data-at]")) over(one, Number(one.dataset.at));
  };
  atWidth(below, (width) => {
    const room = Math.max(1, Math.min(many, Math.floor(width / nameWidth)));
    const step = Math.ceil(many / room);
    const places = room >= 3 || many <= room ? long.map((_, at) => at).filter((at) => at % step === 0) : [0, many - 1];
    below.replaceChildren(...[...new Set(places)].map((at) => make("span", { "data-at": x(at) }, short[at] ?? "")));
    settle(below);
    settle(plot);
  });
  // Pointing at it, or the arrow keys, tell one point after the other.
  let looked = -1;
  const look = (at: number) => {
    looked = at;
    const none = at < 0;
    cursor.hidden = none;
    tip.hidden = none;
    if (none) return;
    cursor.style.left = `${x(at)}%`;
    const values = series.map(({ name, values }) => {
      const value = values[at];
      const words = value === null || value === undefined ? say("missing") : numeral(value, unit);
      return single || !name ? words : `${name} ${words}`;
    });
    const words = `${long[at]}: ${values.join(", ")}${at === running ? ` (${say("running")})` : ""}`;
    tip.textContent = words;
    over(tip, x(at));
  };
  const nearest = (event: Event) => {
    const box = plot.firstElementChild?.getBoundingClientRect();
    if (!box || box.width === 0) return;
    const part = ((event as PointerEvent).clientX - box.left) / box.width;
    const at = kind === "bar" ? Math.floor(part * many) : Math.round(part * (many - 1));
    look(Math.max(0, Math.min(many - 1, at)));
  };
  plot.addEventListener("pointermove", nearest);
  plot.addEventListener("pointerdown", nearest);
  plot.addEventListener("pointerleave", () => look(-1));
  figure.addEventListener("blur", () => look(-1));
  figure.addEventListener("keydown", (event) => {
    const { key } = event;
    const to =
      key === "ArrowRight"
        ? looked + 1
        : key === "ArrowLeft"
          ? (looked < 0 ? many : looked) - 1
          : key === "Home"
            ? 0
            : -1;
    const at = key === "End" ? many - 1 : to;
    if (key === "Escape") return look(-1);
    if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(key)) return;
    event.preventDefault();
    look(Math.max(0, Math.min(many - 1, at)));
    live.textContent = tip.textContent;
  });
  const words = make("p", { class: "hz-unseen", id: said }, inWords(read));
  host.append(
    ...[
      titled(title, fresh("title")),
      legend(series),
      figure,
      goal !== null && make("p", { class: "hz-goal-said" }, say("goal", { value: numeral(goal, unit) })),
      words,
      live,
    ].filter((one) => one instanceof Node),
  );
  if (!single) {
    // Several lines have no numbers of their own: the ground and the top say how high they are.
    plot.append(
      make("span", { class: "hz-scale hz-top" }, numeral(high, unit)),
      make("span", { class: "hz-scale" }, numeral(low, unit)),
    );
  }
}

const across = (at: number, name: string) => draw("line", { x1: 0, x2: 100, y1: at, y2: at, class: name });
const dot = (x: number, y: number, paint: string) =>
  make("i", { class: "hz-dot", style: `left:${x.toFixed(2)}%;top:${y.toFixed(2)}%;background:${paint}` });

/** The places of the values that follow each other without a gap. */
function runs(values: readonly (number | null)[]): number[][] {
  const found: number[][] = [];
  let run: number[] = [];
  values.forEach((value, at) => {
    if (value !== null) run.push(at);
    else if (run.length > 0) {
      found.push(run);
      run = [];
    }
  });
  return run.length > 0 ? [...found, run] : found;
}
