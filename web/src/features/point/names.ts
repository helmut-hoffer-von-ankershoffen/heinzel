// The plain name of what the person points at. First what a screen reader says, then the title of the part it is in,
// then the page; never a class name or a tag. Only an element that has such a name is a stop of the picker: the boxes
// that hold a layout together are passed over.
import { t } from "@/i18n";

/** What is black in every picture and never named by what it holds. A page marks its own with `data-private`. */
export const PRIVATE =
  '[data-private], input[type="password"], [autocomplete~="current-password"], [autocomplete~="new-password"], ' +
  '[autocomplete~="one-time-code"], [autocomplete^="cc-"]';
/** What is black in a picture of something beside it: the terminal shows what only its own user looks at. */
export const BESIDE = "[data-private-beside]";
/** The picker and the sheet themselves: never pointed at, never in a picture. */
export const OWN = "[data-point]";

const CONTROL =
  "button, a[href], input, select, textarea, summary, [role=button], [role=link], [role=switch], [role=tab], " +
  "[role=checkbox], [role=radio], [role=menuitem], [role=option], [role=combobox], [role=slider]";
const HEADING = "h1, h2, h3, h4, h5, h6, [role=heading]";
const REGION =
  "section, article, aside, nav, header, footer, main, form, dialog, fieldset, table, figure, ul, ol, " +
  "[role=region], [role=dialog], [role=alertdialog], [role=navigation], [role=group], [role=list], [role=menu], " +
  "[role=tabpanel], [role=radiogroup], [role=status], [role=alert]";
/** What a title belongs to: the nearest of these around it. A list never takes the title of its first card. */
const TITLED =
  "section, article, aside, nav, main, form, dialog, fieldset, table, figure, li, ul, ol, [role=region], " +
  "[role=dialog], [role=alertdialog], [role=navigation], [role=group], [role=listitem], [role=list], [role=menu], " +
  "[role=tabpanel], [role=radiogroup]";
const PICTURE = "img, video, canvas, svg[role=img], [role=img]";
const LENGTH = 60;
/** Smaller than this in either direction nothing is a stop: the parent is meant. */
const LEAST = 6;

/** One line, at most `LENGTH` characters. */
function short(text: string | null | undefined): string {
  const line = (text ?? "").replace(/\s+/g, " ").trim();
  return line.length > LENGTH ? `${line.slice(0, LENGTH - 1).trimEnd()}…` : line;
}

/** The text a person sees or hears in `element`; what is private, itself or in it, is left out. */
function wordsIn(element: Element): string {
  if (element.closest(PRIVATE)) return "";
  if (!element.querySelector(`${PRIVATE}, svg, [aria-hidden=true], style, script`)) return short(element.textContent);
  const copy = element.cloneNode(true) as Element;
  for (const inner of copy.querySelectorAll(`${PRIVATE}, svg, [aria-hidden=true], style, script`)) inner.remove();
  return short(copy.textContent);
}

function labelled(element: Element): string {
  const ids = element.getAttribute("aria-labelledby")?.split(/\s+/) ?? [];
  const parts = ids.map((id) => element.ownerDocument.getElementById(id)).filter((part) => part !== null);
  return short(parts.map((part) => wordsIn(part)).join(" ")) || short(element.getAttribute("aria-label"));
}

/** The words right in `element`, not in an element inside it: what makes a plain box a piece of text. */
const hasOwnWords = (element: Element): boolean =>
  [...element.childNodes].some((node) => node.nodeType === Node.TEXT_NODE && node.textContent?.trim());

/** The name of `element` alone, or nothing when it is only a box around others. */
export function ownName(element: Element): string {
  if (element.closest(PRIVATE)) return t("point.private");
  // The row that holds a pane's buttons is called "Actions" everywhere: that says nothing about the place.
  if (element.matches("[data-pane-actions]")) return "";
  const said = labelled(element);
  if (said) return said;
  if (element.matches("input, select, textarea")) {
    const labels = [...((element as HTMLInputElement).labels ?? [])].map(wordsIn).join(" ");
    return short(labels) || short(element.getAttribute("placeholder")) || short(element.getAttribute("title"));
  }
  if (element.matches(PICTURE)) {
    const alt = element.getAttribute("alt") ?? element.querySelector("title")?.textContent;
    return short(alt) || short(element.getAttribute("title"));
  }
  if (element.matches(`${CONTROL}, ${HEADING}`)) return wordsIn(element) || short(element.getAttribute("title"));
  if (element.matches(`${REGION}, ${TITLED}`)) {
    const title = [
      ...element.querySelectorAll(`:scope > legend, :scope > caption, :scope > figcaption, ${HEADING}`),
    ].find((found) => found.closest(TITLED) === element || element.matches("main, header, footer"));
    if (title) return wordsIn(title);
    if (!element.matches("li, [role=listitem]")) return "";
  }
  if (element instanceof HTMLElement && hasOwnWords(element)) return wordsIn(element);
  return short(element.getAttribute("title"));
}

const large = (element: Element): boolean => {
  const box = element.getBoundingClientRect();
  return box.width >= LEAST && box.height >= LEAST;
};

/** Whether two elements are drawn over the same place, within a few pixels. */
function sameBox(one: Element, other: Element): boolean {
  const a = one.getBoundingClientRect();
  const b = other.getBoundingClientRect();
  return (["left", "top", "right", "bottom"] as const).every((edge) => Math.abs(a[edge] - b[edge]) <= 3);
}

/**
 * The stops from what was hit outwards, each with a name. A control swallows what it is made of: inside a button the
 * button is meant. Of two that cover the same place only the inner one stays.
 */
export function stopsFrom(hit: Element): Element[] {
  const stops: Element[] = [];
  const secret = hit.closest(PRIVATE);
  const control = hit.closest(CONTROL);
  for (let at: Element | null = secret ?? control ?? hit; at && at !== document.body; at = at.parentElement) {
    if (at.closest(OWN) || !(at instanceof HTMLElement || at.matches("svg[role=img]"))) continue;
    if (!large(at) || !ownName(at)) continue;
    const last = stops.at(-1);
    if (last && sameBox(last, at)) continue;
    stops.push(at);
  }
  if (!stops.length) {
    const page = document.querySelector("#content") ?? document.body;
    stops.push(page);
  }
  return stops;
}

/** Whether `element` can be stopped at by itself. */
const isStop = (element: Element): boolean =>
  (element instanceof HTMLElement || element.matches("svg[role=img]")) && large(element) && ownName(element) !== "";

/** The stops right inside `parent`, in the order of the page. */
function stopsIn(parent: Element): Element[] {
  const found: Element[] = [];
  for (const child of parent.children) {
    if (child.matches(`${OWN}, [inert], [aria-hidden=true], script, style`)) continue;
    if (getComputedStyle(child).visibility === "hidden") continue;
    if (isStop(child)) found.push(child);
    else if (!child.matches(CONTROL)) found.push(...stopsIn(child));
  }
  return found;
}

/** The stop beside `stop` on the same level of `around` (what is wider, or the page): `by` 1 the next, -1 the one before. */
export function besideOf(stop: Element, around: Element, by: 1 | -1): Element | null {
  const level = stopsIn(around);
  const at = level.findIndex((element) => element.contains(stop));
  return at < 0 ? (level[0] ?? null) : (level[at + by] ?? null);
}

/** The first stop inside `stop`; a control is taken whole. */
export const firstIn = (stop: Element): Element | null =>
  stop.matches(`${CONTROL}, ${PRIVATE}`) ? null : (stopsIn(stop)[0] ?? null);

/** The part of the page `element` is in: the nearest one around it with a name of its own. */
function regionOf(element: Element): string {
  const own = ownName(element);
  for (let at = element.parentElement; at && at !== document.body; at = at.parentElement) {
    if (!at.matches(`${REGION}, ${TITLED}`) || at.matches("ul, ol")) continue;
    const name = ownName(at);
    if (name && name !== own) return name;
  }
  return "";
}

/** The plain name the top bar gives the page. Never the address: an id or a token in it is nobody's business. */
export const pageName = (): string =>
  short(document.querySelector("[data-page-name]")?.getAttribute("data-page-name")) || t("point.page");

/** What a person calls such an element, for "the card "Doctor"". */
export type Sort = "button" | "link" | "field" | "card" | "dialog" | "picture" | "text" | "part";
const FIELD =
  "input, select, textarea, [role=combobox], [role=slider], [role=switch], [role=checkbox], [role=radio], [role=textbox]";
export function sortOf(element: Element): Sort {
  if (element.closest(PRIVATE) || element.matches(FIELD)) return "field";
  if (element.matches("a[href], [role=link]")) return "link";
  if (element.matches(CONTROL)) return "button";
  if (element.matches(PICTURE)) return "picture";
  if (element.matches("dialog, [role=dialog], [role=alertdialog]")) return "dialog";
  if (element.matches("li, article, [role=listitem]")) return "card";
  return element.matches(HEADING) || (!element.matches(REGION) && hasOwnWords(element)) ? "text" : "part";
}

/** "Join (in Calendar)": the name of `element` first, then the part it is in; the page when it has none. */
export function nameOf(element: Element): string {
  const own = ownName(element);
  const region = regionOf(element);
  if (!own) return region || pageName();
  if (!region || region === pageName() || own.startsWith(region)) return own;
  return t("point.within", { region, name: own });
}
