// A picture of one part of the page, made in the page itself: no screen recording, no dependency, no server. The page
// is copied, everything private in the copy is painted over before a single pixel exists, the page's own styles go
// along as text, and the browser draws the copy as an SVG image (`foreignObject`), of which the part around the chosen
// element is kept. Neither the desktop app's bridge nor WKWebView offers the page a picture of itself today.

import { OWN, PRIVATE } from "./names";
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

const dataUrls = new Map<string, Promise<string>>();
/** A file of this origin as a data URL; an empty one for anything else: a picture never fetches from elsewhere. */
function asData(address: string): Promise<string> {
  const url = new URL(address, document.baseURI);
  if (url.protocol === "data:") return Promise.resolve(address);
  if (url.origin !== window.location.origin) return Promise.resolve("data:,");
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

/** Shift `copy` by what its box is scrolled; the box itself shows no other part of what it holds. */
function shift(copy: HTMLElement | SVGElement, x: number, y: number): void {
  const [left = 0, top = 0] = (copy.style.translate || "0 0").split(/\s+/).map((part) => Number.parseFloat(part) || 0);
  copy.style.setProperty("translate", `${left + x}px ${top + y}px`, "important");
}

type Styled = HTMLElement | SVGElement;
const styled = (node: Element): node is Styled => "style" in node;

/** Bring what only the live page knows into its copy: what was typed, chosen, drawn, scrolled and opened. */
async function settle(original: Element, copy: Element): Promise<void> {
  const waiting: Promise<void>[] = [];
  const visit = (from: Element, to: Element): void => {
    if (!styled(to)) return;
    if (from.matches(PRIVATE)) {
      blacken(from, to);
      return;
    }
    if (from instanceof HTMLInputElement) {
      if (from.type === "checkbox" || from.type === "radio") to.toggleAttribute("checked", from.checked);
      else to.setAttribute("value", from.value);
    } else if (from instanceof HTMLTextAreaElement) to.textContent = from.value;
    else if (from instanceof HTMLSelectElement)
      for (const [index, option] of [...(to as HTMLSelectElement).options].entries())
        option.toggleAttribute("selected", from.options[index]?.selected ?? false);
    else if (from instanceof HTMLImageElement) {
      to.removeAttribute("srcset");
      to.removeAttribute("loading");
      waiting.push(asData(from.currentSrc || from.src).then((data) => to.setAttribute("src", data)));
    }
    // Both lists are read before anything moves: a dropped or replaced child must not shift the pairs.
    const children = [...from.children].map((child, index) => [child, to.children[index]] as const);
    for (const [child, twin] of children) {
      if (!twin) continue;
      if (child.matches(`${OWN}, script, noscript, link, template`)) twin.remove();
      else if (child instanceof HTMLCanvasElement) twin.replaceWith(drawn(child, twin));
      else visit(child, twin);
    }
    if (from instanceof HTMLDialogElement && from.matches(":modal")) onTop(from, to as HTMLElement);
    const { scrollLeft, scrollTop } = from;
    if ((scrollLeft || scrollTop) && from !== document.documentElement && from !== document.body)
      for (const [child, twin] of children) {
        if (!twin || !styled(twin)) continue;
        const { position } = getComputedStyle(child);
        if (position === "fixed") continue;
        shift(twin, -scrollLeft, -scrollTop + (position === "sticky" ? stuckBy(child, scrollTop) : 0));
      }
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
    ["z-index", "2147483000"],
  ] as const)
    copy.style.setProperty(name, value, "important");
  const shade = document.createElementNS(XHTML, "div") as HTMLElement;
  shade.style.cssText = "position:fixed;inset:0;z-index:2147482999";
  shade.style.background = getComputedStyle(dialog, "::backdrop").backgroundColor;
  copy.before(shade);
}

/** The page as one SVG document. Exported for its test: what is private must never be in this text. */
export async function pageAsSvg(view: { width: number; height: number }): Promise<string> {
  const root = document.documentElement;
  const copy = root.cloneNode(true) as HTMLElement;
  copy.querySelector("head")?.remove();
  copy.classList.add("point-root");
  copy.removeAttribute("data-pointing");
  const body = copy.querySelector("body");
  // Side by side, as both were a moment ago; the live page is only read.
  const [css] = await Promise.all([styles(), body ? settle(document.body, body) : undefined]);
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

/** Take the picture of `element` as it stands in the window now. */
export async function takePicture(element: Element): Promise<Picture> {
  const view = windowSize();
  const crop = cropAround(element.getBoundingClientRect(), view);
  const image = await load(await pageAsSvg(view));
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
  return { url: packed(canvas), width: crop.width, height: crop.height };
}
