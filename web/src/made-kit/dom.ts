// How the kit makes what it shows: elements with checked words in them, never HTML from a text.
type Child = Node | string | null | undefined | false;
type Given = Record<string, string | number | boolean | null | undefined | ((event: Event) => void)>;

const SVG = "http://www.w3.org/2000/svg";

function fill<E extends Element>(to: E, given: Given, children: readonly Child[]): E {
  for (const [name, value] of Object.entries(given)) {
    if (typeof value === "function") to.addEventListener(name, value);
    else if (value !== null && value !== undefined && value !== false)
      to.setAttribute(name, value === true ? "" : String(value));
  }
  to.append(...children.filter((one): one is Node | string => one !== null && one !== undefined && one !== false));
  return to;
}
export const make = <K extends keyof HTMLElementTagNameMap>(name: K, given: Given = {}, ...children: Child[]) =>
  fill(document.createElement(name), given, children);
export const draw = <K extends keyof SVGElementTagNameMap>(name: K, given: Given = {}, ...children: Child[]) =>
  fill(document.createElementNS(SVG, name), given, children);

/** What a part was told and what the person did to it since. It outlives a new drawing of the page. */
export type State = Record<string, unknown>;

let count = 0;
export const fresh = (what: string) => `hz-${what}-${++count}`;

/** Calls `act` with the width once it is known, and at each new one. */
export function atWidth(element: Element, act: (width: number) => void): void {
  let last = -1;
  const measure = () => {
    const width = Math.round(element.getBoundingClientRect().width);
    if (width <= 0 || width === last) return;
    last = width;
    act(width);
  };
  if (typeof ResizeObserver !== "undefined") new ResizeObserver(measure).observe(element);
  requestAnimationFrame(measure);
}
