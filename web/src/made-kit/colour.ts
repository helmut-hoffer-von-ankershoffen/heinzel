// A page keeps its shapes and loses its paint: every colour typed into it becomes the nearest one of the theme, so that
// it stays readable when the person changes the theme or the light. Letters are the theme's, and sizes are its steps.
type Use = "ink" | "ground" | "line" | "drawn";
type Rgb = readonly [red: number, green: number, blue: number, alpha: number];

// The names people and models really write; any other name of a colour becomes ink, ground or line.
const NAMES: Record<string, string> = {
  black: "000", white: "fff", gray: "808080", grey: "808080", silver: "c0c0c0", lightgray: "d3d3d3", lightgrey: "d3d3d3",
  darkgray: "a9a9a9", darkgrey: "a9a9a9", dimgray: "696969", gainsboro: "dcdcdc", whitesmoke: "f5f5f5", slategray: "708090",
  red: "f00", darkred: "8b0000", crimson: "dc143c", firebrick: "b22222", salmon: "fa8072", tomato: "ff6347", coral: "ff7f50",
  orange: "ffa500", darkorange: "ff8c00", gold: "ffd700", yellow: "ff0", khaki: "f0e68c", brown: "a52a2a", tan: "d2b48c",
  green: "008000", lime: "0f0", limegreen: "32cd32", forestgreen: "228b22", seagreen: "2e8b57", darkgreen: "006400",
  lightgreen: "90ee90", olive: "808000", teal: "008080", turquoise: "40e0d0", cyan: "0ff", aqua: "0ff", blue: "00f",
  navy: "000080", darkblue: "00008b", royalblue: "4169e1", steelblue: "4682b4", dodgerblue: "1e90ff", skyblue: "87ceeb",
  lightblue: "add8e6", cornflowerblue: "6495ed", indigo: "4b0082", purple: "800080", violet: "ee82ee", magenta: "f0f",
  fuchsia: "f0f", orchid: "da70d6", plum: "dda0dd", pink: "ffc0cb", hotpink: "ff69b4", beige: "f5f5dc", ivory: "fffff0",
}; // biome-ignore format: a table of names
/** Letters of one `style`, one sheet, one declaration; what is longer goes. */
const [MOST_STYLE, MOST_SHEET, MOST_DECLARED] = [2_000, 20_000, 500];
const COLOUR = new RegExp(
  `#[0-9a-f]{3,8}\\b|\\b(?:rgb|hsl|hwb|lab|lch|oklab|oklch|color)a?\\([^()]*\\)|(?<![\\w-])(?:${Object.keys(NAMES).join("|")})(?![\\w-])`,
  "gi",
);

function hex(text: string): Rgb {
  const wide = text.length <= 4 ? [...text].map((one) => one + one).join("") : text;
  const at = (from: number) => Number.parseInt(wide.slice(from, from + 2), 16);
  return [at(0), at(2), at(4), wide.length >= 8 ? at(6) / 255 : 1];
}

function fromHsl(hue: number, saturation: number, light: number, alpha: number): Rgb {
  const spread = saturation * Math.min(light, 1 - light);
  const one = (at: number) => {
    const k = (at + hue / 30) % 12;
    return 255 * (light - spread * Math.max(-1, Math.min(k - 3, 9 - k, 1)));
  };
  return [one(0), one(8), one(4), alpha];
}

function read(said: string): Rgb | null {
  const text = said.toLowerCase();
  if (text.startsWith("#")) return hex(text.slice(1));
  if (Object.hasOwn(NAMES, text)) return hex(NAMES[text] as string);
  const [kind = "", inside = ""] = text.replace(")", "").split("(");
  const numbers = inside.split(/[\s,/]+/).filter(Boolean);
  const of = (at: number, whole: number) => {
    const one = numbers[at] ?? "";
    return one.endsWith("%") ? (Number.parseFloat(one) / 100) * whole : Number.parseFloat(one);
  };
  const alpha = numbers.length > 3 ? of(3, 1) : 1;
  const found: Rgb | null = kind.startsWith("rgb")
    ? [of(0, 255), of(1, 255), of(2, 255), alpha]
    : kind.startsWith("hsl")
      ? fromHsl(((of(0, 360) % 360) + 360) % 360, of(1, 1), of(2, 1), alpha)
      : null;
  return found?.every(Number.isFinite) ? found : null;
}

/** Where on the wheel each of the theme's colours begins, in degrees. */
const WHEEL: readonly [number, string][] = [
  [345, "--bad"], [250, "--series-4"], [170, "--series-2"], [70, "--ok"], [40, "--series-3"], [15, "--series-1"], [0, "--bad"],
]; // biome-ignore format: a table

/** The theme's colour for a typed one, by what it is used for. */
export function themed(said: string, use: Use): string {
  const rgb = read(said);
  if (!rgb) return use === "ink" ? "var(--ink)" : use === "line" ? "var(--line)" : "var(--soft)";
  const [red, green, blue] = [rgb[0] / 255, rgb[1] / 255, rgb[2] / 255];
  const [low, high] = [Math.min(red, green, blue), Math.max(red, green, blue)];
  const [spread, light] = [high - low, (high + low) / 2];
  if (rgb[3] < 0.05) return "transparent";
  if (rgb[3] < 0.35) return use === "ink" ? "var(--quiet)" : use === "line" ? "var(--line)" : "var(--soft)";
  // Nearly grey, or so dark that nobody sees which colour it is.
  if (spread < 0.12 || light < 0.13) {
    if (use === "line") return light < 0.3 ? "var(--ink)" : "var(--line)";
    if (use === "ink") return light < 0.36 || light > 0.75 ? "var(--ink)" : "var(--quiet)";
    if (light < 0.36) return "var(--ink)";
    return light < 0.62 ? "var(--quiet)" : light < 0.88 ? "var(--line)" : light < 0.975 ? "var(--soft)" : "var(--card)";
  }
  const turn =
    high === red
      ? ((green - blue) / spread) % 6
      : high === green
        ? (blue - red) / spread + 2
        : (red - green) / spread + 4;
  const degrees = (turn * 60 + 360) % 360;
  const name = WHEEL.find(([from]) => degrees >= from)?.[1] ?? "--series-1";
  if (use === "ink") return light > 0.86 ? "var(--ink)" : `color-mix(in srgb, var(${name}) 60%, var(--ink))`;
  return light > 0.86 ? tint(name) : `var(${name})`;
}
const tint = (name: string) => `color-mix(in srgb, var(${name}) 16%, var(--card))`;

/** What a page paints behind words is pale in every theme, so that its words, and the parts of the kit in it, can be
 * read there whatever the page thought of. What has no words in it, such as a bar drawn by hand, keeps the full colour. */
function ground(value: string): string {
  const drawing = /conic-gradient|url\(/i.test(value);
  const first = value.match(COLOUR)?.[0];
  const solid = drawing
    ? painted(value, "drawn")
    : /gradient/i.test(value)
      ? themed(first ?? "", "drawn")
      : painted(value, "drawn");
  if (drawing) return `background:${solid}`;
  const pale = solid
    .replace(/^var\((--(?:series-\d|accent|ok|warn|bad))\)/, (_, name: string) => tint(name))
    .replace(/^var\((--[\w-]+)\)/, (said, name: string) => (KEPT.has(name) ? said : tint(name)))
    .replace(/^var\(--ink\)/, "var(--soft)")
    .replace(/^var\(--quiet\)/, "var(--line)");
  return `--hz-solid:${solid};background:${pale}`;
}

const USE: readonly [RegExp, Use][] = [
  [/^(?:color|-webkit-text-fill-color|caret-color|text-decoration(?:-color)?)$/, "ink"],
  [/^(?:border|outline|column-rule)/, "line"],
  [/^(?:fill|stroke|stop-color|flood-color|accent-color)$/, "drawn"],
];
const usedFor = (name: string): Use => USE.find(([pattern]) => pattern.test(name))?.[1] ?? "ground";
const painted = (value: string, use: Use) => value.replace(COLOUR, (one) => themed(one, use));

const STEPS: readonly [most: number, size: string][] = [
  [12.9, "var(--text-small)"], [16.5, "var(--text)"], [21, "1.25rem"], [28, "1.6rem"], [40, "2.25rem"], [60, "3.25rem"],
]; // biome-ignore format: a table
const PIXELS: Record<string, number> = { px: 1, pt: 4 / 3, rem: 16, em: 15, "%": 0.15, vw: 5, vh: 5 };
const WORDS = new Set("xx-small x-small small smaller medium large larger x-large xx-large inherit".split(" "));

/** The nearest step of the theme's sizes. */
export function step(value: string): string {
  const text = value.trim().toLowerCase();
  const found = /^([\d.]+)(px|pt|rem|em|%|vw|vh)$/.exec(text);
  if (!found) return WORDS.has(text) || /^(?:var|clamp|calc|min|max)\(/.test(text) ? text : "";
  const size = Number(found[1]) * (PIXELS[found[2] ?? "px"] ?? 1);
  return STEPS.find(([most]) => size <= most)?.[1] ?? "4.5rem";
}

// What the theme says and a page doesn't.
const OURS =
  /^(?:letter-spacing|word-spacing|font|font-family|text-shadow|box-shadow|filter|backdrop-filter|color-scheme|font-variant.*|forced-color-adjust)$/;

/** One declaration as the theme has it; empty when it goes. `drawn`: inside a drawing, where a size is one of the
 * drawing and no size of letters on the screen. */
export function declared(name: string, value: string, drawn = false): string {
  const low = name.trim().toLowerCase();
  const said = value.trim();
  const urgent = said.slice(-9).toLowerCase() === "important" && said.slice(0, -9).trimEnd().endsWith("!");
  const last = urgent ? " !important" : "";
  const plain = urgent ? said.slice(0, -9).trimEnd().slice(0, -1).trimEnd() : said;
  if (low === "font-family" || low === "font") {
    const mono = /mono|courier|consolas|menlo/i.test(plain) ? `font-family:var(--mono)${last}` : "";
    const size = low === "font" && !drawn ? step(/[\d.]+(?:px|pt|rem|em|%)/i.exec(plain)?.[0] ?? "") : "";
    return [mono, size && `font-size:${size}${last}`].filter(Boolean).join(";");
  }
  if (OURS.test(low)) return "";
  // The frame is as tall as what is in it: a page as tall as its window would never stop growing.
  if (/^(?:min-)?(?:height|block-size)$/.test(low) && /\d[sdl]?v(?:h|b|max|min)\b/.test(plain)) return "";
  if (/^background(?:-color|-image)?$/.test(low) && !drawn)
    return ground(plain)
      .split(";")
      .map((one) => one + last)
      .join(";");
  if (low.startsWith("--"))
    // A page may name colours of its own, but not take hz's names for them.
    return KEPT.has(low) || low.startsWith("--hz-") ? "" : `${low}:${painted(plain, "ground")}`;
  if (low === "font-size") {
    const size = drawn ? plain : step(plain);
    return size && `font-size:${size}${last}`;
  }
  const own = low === "color" && /^var\((--[\w-]+)\)$/.exec(plain)?.[1];
  // A name of the page's own may hold a colour meant for a ground: enough of the ink keeps it readable.
  if (own && !KEPT.has(own)) return `color:color-mix(in srgb, var(${own}) 35%, var(--ink))${last}`;
  return `${low}:${painted(plain, usedFor(low))}${last}`;
}

/** hz's own names, which the app sets. */
export const KEPT = new Set(
  "--ink --quiet --soft --line --accent --on-accent --card --field --ok --warn --bad --ring --series-1 --series-2 --series-3 --series-4 --series-5 --font --mono --text --text-small --round --round-big".split(
    " ",
  ),
);

/** Splits at `mark`, but not inside brackets or quotes. */
function split(text: string, mark: string): string[] {
  const found: string[] = [];
  let [depth, from, quote] = [0, 0, ""];
  for (let at = 0; at < text.length; at++) {
    const one = text.charAt(at);
    if (quote) quote = one === quote ? "" : quote;
    else if (one === '"' || one === "'") quote = one;
    else if (one === "(") depth++;
    else if (one === ")") depth--;
    else if (one === mark && depth <= 0) {
      found.push(text.slice(from, at));
      from = at + 1;
    }
  }
  return [...found, text.slice(from)];
}

/** Declarations, each as the theme has it. */
const style = (text: string, drawn = false): string =>
  split(text, ";")
    .map((one) => {
      const at = one.indexOf(":");
      return at > 0 && one.length < MOST_DECLARED ? declared(one.slice(0, at), one.slice(at + 1), drawn) : "";
    })
    .filter(Boolean)
    .join(";");

/** Without what stands between comment marks. */
function uncommented(text: string): string {
  let [kept, from] = ["", 0];
  for (;;) {
    const start = text.indexOf("/*", from);
    if (start < 0) return kept + text.slice(from);
    kept += text.slice(from, start);
    const end = text.indexOf("*/", start + 2);
    if (end < 0) return kept;
    from = end + 2;
  }
}

/** What stands in the innermost brackets, for `whom`. The page as a whole is hz's: of it only names for colours count. */
function block(whom: string, inside: string): string {
  const whole = whom.split(",").every((one) => ["html", "body", ":root"].includes(one.trim().toLowerCase()));
  return whole
    ? style(
        split(inside, ";")
          .filter((one) => one.trim().startsWith("--"))
          .join(";"),
      )
    : style(inside);
}

/** A whole sheet: what stands in the innermost brackets are declarations; a line without brackets, such as `@import`,
 * goes. Read letter by letter, once: a page can make its text as long and as odd as it likes. */
export function sheet(said: string): string {
  if (said.length > MOST_SHEET) return "";
  const text = uncommented(said);
  let [kept, from, whom, open] = ["", 0, "", false];
  for (let at = 0; at < text.length; at++) {
    const one = text.charAt(at);
    if (one !== "{" && one !== "}") continue;
    const passage = text.slice(from, at);
    if (one === "{") {
      whom = passage.slice(passage.lastIndexOf(";") + 1).trim();
      kept += `${whom}{`;
    } else kept += open ? `${block(whom, passage)}}` : "}";
    open = one === "{";
    from = at + 1;
  }
  return kept;
}

const PAINTED = new Set(["fill", "stroke", "stop-color", "color", "bgcolor"]);
/** An attribute of an element, as the theme has it; null when it goes. */
export function attribute(name: string, value: string, drawn: boolean): string | null {
  if (name === "style") return value.length > MOST_STYLE ? "" : style(uncommented(value), drawn);
  if (name === "font-family") return null;
  if (!PAINTED.has(name)) return value;
  return painted(value, name === "color" ? "ink" : "drawn");
}
