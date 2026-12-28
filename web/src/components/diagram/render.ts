// One diagram, from Mermaid's words to the text of a picture. The words come from a model or a stranger, so: Mermaid's
// strictest level, which takes no HTML, no click and no address outside; how it looks and how large it may get is said
// here and no line in the diagram can change it; and what comes out is looked through once more before anybody sees it.
import mermaid from "mermaid";
import type { Look } from "./look";
import { FONT, paint, type Rgb } from "./paint";

export type Ask = { text: string; look: Look; width: number };
export type Drawn = {
  svg: string;
  width: number;
  height: number;
  /** `accTitle` and `accDescr` of the diagram; empty when it has none. */
  title: string;
  about: string;
};
/** Why there is no picture: the words are wrong, too much, of a kind Mermaid doesn't know, or it took too long. */
export type Why = "wrong" | "much" | "kind" | "slow" | "none";
export type Undrawn = { why: Why; line?: number; said?: string };

/** Each far above what a person can read in one picture, and far below what holds a phone. */
export const LIMITS = {
  maxSourceLength: 20_000,
  maxNodes: 300,
  maxEdges: 400,
  maxDepth: 12,
  maxOutputLength: 1_000_000,
} as const;
/** What a line in the diagram may not change. Mermaid keeps its own list beside it, such as the limits. */
const OURS = [
  ...["theme", "themeVariables", "themeCSS", "darkMode", "fontFamily", "altFontFamily", "fontSize"],
  ...["securityLevel", "secure", "htmlLabels", "imageLabels"],
];
/** The dates below a plan run into each other in less. */
const PLAN = 600;

const TAG = /<(\/?)([a-z][\w:-]*)((?:[^"'>]|"[^"]*"|'[^']*')*)>/gi;
const NEVER = /^(?:script|style|foreignObject|image|iframe|use|animate|set|a)$/i;

const plain = (words = "") =>
  words
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;|&apos;/g, "'")
    .replace(/&amp;/g, "&")
    .trim();

/** The picture's text with its own size, no link, and `null` if anything in it could run or load. */
export function inert(svg: string, width: number, height: number): string | null {
  let good = true;
  const text = svg.replace(TAG, (tag, _end: string, name: string, attributes: string) => {
    if (/^a$/i.test(name)) return "";
    const bare = attributes.replace(/\sxmlns(?::\w+)?="[^"]*"/g, "");
    if (NEVER.test(name) || /\son\w+\s*=/i.test(bare) || /(?:href|src)\s*=\s*["'](?!#)/i.test(bare)) good = false;
    if (/url\(\s*["']?(?!#|&quot;#)/i.test(bare) || /@import|javascript:/i.test(bare)) good = false;
    // An address may also be written so that the words above don't find it.
    if (/\s(?:style|fill|stroke|filter|mask|clip-path)="[^"]*(?:\\|image-set\(|&#(?!3[49];))/i.test(bare)) good = false;
    return tag;
  });
  if (!good) return null;
  return text.replace(/^<svg[^>]*>/, (root) =>
    root.replace(/\swidth="[^"]*"/, ` width="${width}" height="${height}"`).replace(/max-width:[^;"]*;?/, ""),
  );
}

function undrawn(error: unknown): Undrawn {
  const { code, shortMessage, line } = (error ?? {}) as { code?: string; shortMessage?: string; line?: number };
  if (code === "LIMIT") return { why: "much" };
  if (code === "UNSUPPORTED_DIAGRAM") return { why: "kind" };
  return { why: "wrong", line, said: shortMessage?.replaceAll("`", "").replace(/\s+/g, " ").slice(0, 200) };
}

/** What has to be fetched for it, so that only the drawing itself is timed. It throws only if that can't be had. */
export async function ready(text: string): Promise<void> {
  if (text.length > LIMITS.maxSourceLength) return;
  let type: string;
  try {
    type = mermaid.detectType(text);
  } catch {
    return; // A mistake in the text, such as in its head: `render` meets it again and names it.
  }
  await mermaid.preload({ types: [type], themes: ["default", "dark"] });
}

export async function render({ text, look, width }: Ask, colour: (said: string) => Rgb): Promise<Drawn | Undrawn> {
  if (text.length > LIMITS.maxSourceLength) return { why: "much" };
  try {
    const type = mermaid.detectType(text);
    const drawn = await mermaid.render("diagram", text, {
      availableWidth: width,
      config: {
        securityLevel: "stricter",
        secure: OURS,
        limits: LIMITS,
        theme: look.dark ? "dark" : "default",
        themeVariables: paint(look, type, colour),
        fontFamily: FONT,
        gantt: { useWidth: Math.max(PLAN, width) },
        timeline: { leftMargin: 40 },
      },
    });
    const [wide, high] = [Math.ceil(drawn.width), Math.ceil(drawn.height)];
    const svg = inert(drawn.svg, wide, high);
    if (!svg || !(wide > 0) || !(high > 0)) return { why: "wrong" };
    const [title, about] = ["title", "desc"].map((name) =>
      plain(new RegExp(`^<svg[^>]*>(?:<title[^>]*>[^<]*</title>)?\\s*<${name}[^>]*>([^<]*)</${name}>`).exec(svg)?.[1]),
    );
    return { svg, width: wide, height: high, title: title ?? "", about: about ?? "" };
  } catch (error) {
    return undrawn(error);
  }
}
