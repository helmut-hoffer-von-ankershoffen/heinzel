// A picture of one part of the page, made in the page itself: no screen recording, no dependency, no server. The page
// is copied, everything private in the copy is painted over before a single pixel exists, the page's own styles go
// along as text, and the browser draws the copy as an SVG image (`foreignObject`), of which the part around the chosen
// element is kept. Neither the desktop app's bridge nor WKWebView offers the page a picture of itself today.

import { BESIDE, OWN, PRIVATE, stopsFrom } from "./names";
import type { Picture } from "./store";

/** Room around the element, so a small button is seen in its place. */
const AROUND = 28;
const LEAST = { width: 360, height: 200 };
/** The longest side of the kept picture in real pixels, and the size of a data URL the server takes. */
const LONGEST = 2000;
const HEAVIEST = 3_900_000;
const XHTML = "http://www.w3.org/1999/xhtml";
const SVG = "http://www.w3.org/2000/svg";

export type Crop = { left: number; top: number; width: number; height: number };
type Box = { left: number; top: number; right: number; bottom: number };

/** What of the window is kept: the element with some room, at least a readable piece, never outside the window. */
export function cropAround(box: Box, view: { width: number; height: number }): Crop {
  const span = (from: number, to: number, least: number, whole: number) => {
    let start = Math.max(0, Math.min(from, whole) - AROUND);
    let end = Math.min(whole, Math.max(to, 0) + AROUND);
    const missing = Math.min(least, whole) - (end - start);
    if (missing > 0) {
      start = Math.max(0, start - missing / 2);
      end = Math.min(whole, start + Math.min(least, whole));
      start = Math.max(0, end - Math.min(least, whole));
    }
    return [Math.floor(start), Math.ceil(end)] as const;
  };
  const [left, right] = span(box.left, box.right, LEAST.width, view.width);
  const [top, bottom] = span(box.top, box.bottom, LEAST.height, view.height);
  return { left, top, width: right - left, height: bottom - top };
}

const NOTHING = Promise.resolve("data:,");
const dataUrls = new Map<string, Promise<string>>();
/** A file of this origin as a data URL; an empty one for anything else: a picture never fetches from elsewhere. */
function asData(address: string): Promise<string> {
  const url = new URL(address, document.baseURI);
  if (url.protocol === "data:") return Promise.resolve(address);
  if (url.origin !== window.location.origin) return NOTHING;
  let found = dataUrls.get(url.href);
  if (!found) {
    found = fetch(url.href)
      .then((response) => (response.ok ? response.blob() : Promise.reject(new Error(`HTTP ${response.status}`))))
      .then(
        (blob) =>
          new Promise<string>((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(String(reader.result));
            reader.onerror = () => reject(reader.error);
            reader.readAsDataURL(blob);
          }),
      )
      .catch(() => "data:,");
    dataUrls.set(url.href, found);
  }
  return found;
}

const ADDRESS = /url\((?:"([^"]*)"|'([^']*)'|([^)"']*))\)/g;
async function withData(css: string, base: string): Promise<string> {
  const found = new Set<string>();
  for (const match of css.matchAll(ADDRESS)) found.add(match[1] ?? match[2] ?? match[3] ?? "");
  const pairs = [...found]
    .filter((address) => address && !address.startsWith("data:") && !address.startsWith("#"))
    .map(async (address) => [address, await asData(new URL(address, base).href)] as const);
  const known = new Map(await Promise.all(pairs));
  return css.replace(ADDRESS, (whole, a?: string, b?: string, c?: string) => {
    const data = known.get(a ?? b ?? c ?? "");
    return data === undefined ? whole : `url("${data}")`;
  });
}

/** Whether a font file the page declares is really in use: only then it goes along. */
const fontInUse = (rule: CSSFontFaceRule): boolean => {
  const family = rule.style.getPropertyValue("font-family").replace(/["']/g, "");
  return [...document.fonts].some((font) => font.status === "loaded" && font.family.replace(/["']/g, "") === family);
};

/**
 * The page's styles as one text. The copy is drawn in a world of its own without a pointer, a colour scheme or a wish
 * for less motion, so every `@media` is answered here, by the page; `:root` is the copy's own `html`.
 */
async function styles(): Promise<string> {
  const media = new Map<string, boolean>();
  const answer = (query: string) => {
    const known = media.get(query) ?? window.matchMedia(query).matches;
    media.set(query, known);
    return known;
  };
  const sheets = [...document.styleSheets, ...document.adoptedStyleSheets].map(async (sheet) => {
    let rules: CSSRule[];
    try {
      rules = [...sheet.cssRules];
    } catch {
      return ""; // Of another origin: not ours to read.
    }
    if (sheet.disabled || (sheet.media.mediaText && !answer(sheet.media.mediaText))) return "";
    const used = rules.filter((rule) => !(rule instanceof CSSFontFaceRule) || fontInUse(rule));
    const text = used.map((rule) => rule.cssText).join("\n");
    return withData(text, sheet.href ?? document.baseURI);
  });
  const text = (await Promise.all(sheets)).join("\n");
  return text
    .replace(/@media\s+([^{]+)\{/g, (_whole, query: string) =>
      answer(query.trim()) ? "@media all{" : "@media not all{",
    )
    .replace(/:root\b/g, ".point-root");
}

/** The copy must stand still, and as the page stands: nothing enters, blinks or fades in it. */
const STILL =
  "*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important;" +
  "scroll-behavior:auto!important}.point-root,.point-root>body{margin:0;width:100%;height:100%}" +
  "*::-webkit-scrollbar{display:none}";

const pixels = (value: number) => `${value}px`;

/** `copy` as a black box of the size `original` has: what it held is gone from the copy. */
function blacken(original: Element, copy: HTMLElement | SVGElement): void {
  const box = original.getBoundingClientRect();
  copy.replaceChildren();
  for (const name of ["value", "placeholder", "title", "alt", "src", "srcset", "aria-label"])
    copy.removeAttribute(name);
  const style: Record<string, string> = {
    background: "#000",
    color: "#000",
    "border-color": "#000",
    "box-sizing": "border-box",
    width: pixels(box.width),
    height: pixels(box.height),
    flex: "none",
  };
  if (getComputedStyle(original).display === "inline") style.display = "inline-block";
  for (const [name, value] of Object.entries(style)) copy.style.setProperty(name, value, "important");
}

/** How far a stuck header stands from where the flow put it: the copy does not scroll, so nothing sticks there. */
function stuckBy(element: Element, scrolled: number): number {
  const before = element.previousElementSibling;
  const parent = element.parentElement;
  if (!parent) return 0;
  const box = element.getBoundingClientRect();
  const from = before
    ? before.getBoundingClientRect().bottom
    : parent.getBoundingClientRect().top + (Number.parseFloat(getComputedStyle(parent).paddingTop) || 0);
  const by = box.top - from - (Number.parseFloat(getComputedStyle(element).marginTop) || 0);
  return by > 1 && by <= scrolled + 1 ? by : 0;
}

/** Text of its own in the copy, with an element name no style of the page speaks of. */
function words(text: string): HTMLElement {
  const box = document.createElementNS(XHTML, "point-words") as HTMLElement;
  box.textContent = text;
  return box;
}

/** What makes a text field look as it does, and the words in it stand where they stand. */
const FIELD =
  "display box-sizing width height margin padding border border-radius background color font letter-spacing " +
  "text-align text-indent text-transform direction opacity position inset float vertical-align flex align-self " +
  "justify-self grid-area box-shadow";
/** A scrolled text field: a copy of the field would begin again at its first line, which nobody saw. */
function scrolledField(from: HTMLTextAreaElement): HTMLElement {
  const box = document.createElementNS(XHTML, "point-field") as HTMLElement;
  const look = getComputedStyle(from);
  for (const name of FIELD.split(" ")) box.style.setProperty(name, look.getPropertyValue(name), "important");
  if (look.display === "inline" || look.display.startsWith("inline-")) box.style.display = "inline-block";
  box.style.setProperty("overflow", "hidden", "important");
  const text = words(from.value);
  const width = from.clientWidth - Number.parseFloat(look.paddingLeft) - Number.parseFloat(look.paddingRight);
  text.style.cssText = "display:block;overflow-wrap:break-word;line-height:inherit";
  text.style.whiteSpace = look.whiteSpace;
  text.style.width = pixels(width);
  box.style.setProperty("line-height", look.lineHeight, "important");
  shift(text, -from.scrollLeft, -from.scrollTop);
  box.append(text);
  return box;
}

/** Shift `copy` by what its box is scrolled; the box itself shows no other part of what it holds. */
function shift(copy: HTMLElement | SVGElement, x: number, y: number, inline = false): void {
  if (inline) {
    // A piece of a line of text can't be translated.
    for (const [name, value] of [
      ["position", "relative"],
      ["left", pixels(x)],
      ["top", pixels(y)],
    ] as const)
      copy.style.setProperty(name, value, "important");
    return;
  }
  const [left = 0, top = 0] = (copy.style.translate || "0 0").split(/\s+/).map((part) => Number.parseFloat(part) || 0);
  copy.style.setProperty("translate", `${left + x}px ${top + y}px`, "important");
}

function instead(copy: Element, other: Element): Element {
  copy.replaceWith(other);
  return other;
}

type Styled = HTMLElement | SVGElement;
const styled = (node: Element): node is Styled => "style" in node;

/** Bring what only the live page knows into its copy: what was typed, chosen, drawn, scrolled and opened. */
async function settle(original: Element, copy: Element, chosen: Element | null): Promise<void> {
  const waiting: Promise<void>[] = [];
  /** What the person points at is shown; a terminal that only stands beside it is not. */
  const besideIt = (from: Element) =>
    from.matches(BESIDE) && !(chosen && (from.contains(chosen) || stopsFrom(from)[0] === chosen));
  /** Settle `to`, and say what stands for `from` in the copy now: sometimes that is another element. */
  const visit = (from: Element, to: Element): Element => {
    if (!styled(to)) return to;
    if (from.matches(PRIVATE) || besideIt(from)) {
      blacken(from, to);
      return to;
    }
    if (from instanceof HTMLCanvasElement) return instead(to, drawn(from, to));
    if (from instanceof HTMLInputElement) {
      if (from.type === "checkbox" || from.type === "radio") to.toggleAttribute("checked", from.checked);
      else to.setAttribute("value", from.value);
    } else if (from instanceof HTMLTextAreaElement) {
      if (from.scrollTop || from.scrollLeft) return instead(to, scrolledField(from));
      to.textContent = from.value;
      return to;
    } else if (from instanceof HTMLSelectElement)
      for (const [index, option] of [...(to as HTMLSelectElement).options].entries())
        option.toggleAttribute("selected", from.options[index]?.selected ?? false);
    else if (from instanceof HTMLImageElement) {
      to.removeAttribute("srcset");
      to.removeAttribute("loading");
      // One that is not on screen yet stays away: the picture asks nobody for it.
      const seen = from.complete && from.naturalWidth > 0 ? asData(from.currentSrc || from.src) : NOTHING;
      waiting.push(seen.then((data) => to.setAttribute("src", data)));
    }
    // Both lists are read before anything moves: a dropped or replaced child must not shift the pairs.
    const pairs = [...from.children].map((child, index) => [child, to.children[index]] as const);
    const children: [Element, Element][] = [];
    for (const [child, twin] of pairs) {
      if (!twin) continue;
      if (child.matches(`${OWN}, script, noscript, link, template`)) twin.remove();
      else children.push([child, visit(child, twin)]);
    }
    if (from instanceof HTMLDialogElement && from.matches(":modal")) onTop(from, to as HTMLElement);
    const { scrollLeft, scrollTop } = from;
    if ((scrollLeft || scrollTop) && from !== document.documentElement && from !== document.body) {
      for (const [child, twin] of children) {
        if (!styled(twin)) continue;
        const { position, display } = getComputedStyle(child);
        if (position === "fixed") continue;
        const down = -scrollTop + (position === "sticky" ? stuckBy(child, scrollTop) : 0);
        shift(twin, -scrollLeft, down, display === "inline");
      }
      // Its own words are scrolled too: the copy shows the lines that were on screen, not the first ones.
      for (const node of [...to.childNodes]) {
        if (node.nodeType !== Node.TEXT_NODE || !node.textContent?.trim()) continue;
        const moved = words(node.textContent);
        shift(moved, -scrollLeft, -scrollTop, true);
        node.replaceWith(moved);
      }
    }
    return to;
  };
  visit(original, copy);
  await Promise.all(waiting);
}

/** A canvas (the terminal, a chart) as the image it shows now. */
function drawn(canvas: HTMLCanvasElement, copy: Element): Element {
  const image = document.createElementNS(XHTML, "img") as HTMLImageElement;
  for (const { name, value } of copy.attributes)
    if (name !== "width" && name !== "height") image.setAttribute(name, value);
  const box = canvas.getBoundingClientRect();
  image.style.width = pixels(box.width);
  image.style.height = pixels(box.height);
  try {
    image.src = canvas.toDataURL();
  } catch {
    image.src = "data:,"; // It holds pixels of another origin.
  }
  return image;
}

/** A modal dialog stands above the page only while it is open for real: in the copy it is placed there by hand. */
function onTop(dialog: HTMLDialogElement, copy: HTMLElement): void {
  const box = dialog.getBoundingClientRect();
  const place = { position: "fixed", left: box.left, top: box.top, width: box.width, height: box.height };
  for (const [name, value] of Object.entries(place))
    copy.style.setProperty(name, typeof value === "number" ? pixels(value) : value, "important");
  for (const [name, value] of [
    ["margin", "0"],
    ["max-width", "none"],
    ["max-height", "none"],
    // Its place already is where these moved it.
    ["transform", "none"],
    ["translate", "none"],
    ["z-index", "2147483000"],
  ] as const)
    copy.style.setProperty(name, value, "important");
  const shade = document.createElementNS(XHTML, "div") as HTMLElement;
  shade.style.cssText = "position:fixed;inset:0;z-index:2147482999";
  shade.style.background = getComputedStyle(dialog, "::backdrop").backgroundColor;
  copy.before(shade);
}

/** The page as one SVG document. Exported for its test: what is private must never be in this text. */
export async function pageAsSvg(
  view: { width: number; height: number },
  chosen: Element | null = null,
): Promise<string> {
  // A copy in a document that is never shown: in the page itself every image in it would be asked for once more.
  const copy = document.implementation.createHTMLDocument().importNode(document.documentElement, true);
  copy.querySelector("head")?.remove();
  copy.classList.add("point-root");
  copy.removeAttribute("data-pointing");
  const body = copy.querySelector("body");
  // Side by side, as both were a moment ago; the live page is only read.
  const [css] = await Promise.all([styles(), body ? settle(document.body, body, chosen) : undefined]);
  const svg = document.implementation.createDocument(SVG, "svg", null);
  const frame = svg.documentElement;
  frame.setAttribute("width", String(view.width));
  frame.setAttribute("height", String(view.height));
  const holder = svg.createElementNS(SVG, "foreignObject");
  holder.setAttribute("width", "100%");
  holder.setAttribute("height", "100%");
  const sheet = svg.createElementNS(XHTML, "style");
  sheet.textContent = `${css}\n${STILL}`;
  copy.prepend(sheet);
  holder.append(copy);
  frame.append(holder);
  // Control characters are valid in a page and not in XML; one would lose the whole picture.
  const text = new XMLSerializer().serializeToString(svg);
  // biome-ignore lint/suspicious/noControlCharactersInRegex: removing them is the point
  return text.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\ufffe\uffff]/g, "");
}

const frames = (count: number): Promise<void> =>
  new Promise((resolve) => {
    const next = (left: number) => (left ? requestAnimationFrame(() => next(left - 1)) : resolve());
    next(count);
  });

async function load(svg: string): Promise<HTMLImageElement> {
  const image = new Image();
  image.decoding = "sync";
  image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  await image.decode();
  // WebKit says it is ready before the images and fonts inside are.
  if (/url\("data:font|<img /.test(svg)) await frames(3);
  return image;
}

/** `canvas` as a data URL the server takes: a PNG, or a JPEG when that is too heavy. */
export function packed(canvas: HTMLCanvasElement): string {
  const sharp = canvas.toDataURL("image/png");
  if (sharp.length <= HEAVIEST) return sharp;
  const lighter = canvas.toDataURL("image/jpeg", 0.85);
  if (lighter.length <= HEAVIEST) return lighter;
  throw new Error("The picture is too large.");
}

/** The window as the page is laid out in it, also while a part of it is zoomed or under a keyboard. */
export const windowSize = () => ({ width: window.innerWidth, height: window.innerHeight });

/** Frame what was chosen, as the picker did: the picture shows more than that. What fills the picture needs no frame. */
function markSpot(context: CanvasRenderingContext2D, box: Box, crop: Crop): void {
  const [left, top] = [box.left - 3, box.top - 3];
  const [width, height] = [box.right - box.left + 6, box.bottom - box.top + 6];
  if (width >= crop.width && height >= crop.height) return;
  context.strokeStyle =
    getComputedStyle(document.documentElement).getPropertyValue("--color-primary").trim() || "#a64028";
  context.lineWidth = 2;
  context.beginPath();
  context.roundRect(left, top, width, height, 6);
  context.stroke();
}

/** Take the picture of `element` as it stands in the window now. */
export async function takePicture(element: Element): Promise<Picture> {
  const view = windowSize();
  const box = element.getBoundingClientRect();
  const crop = cropAround(box, view);
  const image = await load(await pageAsSvg(view, element));
  const scale = Math.min(Math.max(window.devicePixelRatio, 1), 2, LONGEST / Math.max(crop.width, crop.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(crop.width * scale);
  canvas.height = Math.round(crop.height * scale);
  const context = canvas.getContext("2d");
  if (!context) throw new Error("No canvas.");
  context.fillStyle = getComputedStyle(document.body).backgroundColor;
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.setTransform(scale, 0, 0, scale, -crop.left * scale, -crop.top * scale);
  context.drawImage(image, 0, 0, view.width, view.height);
  markSpot(context, box, crop);
  return { url: packed(canvas), width: crop.width, height: crop.height };
}
