// The parts a Heinzel's page is built from, and the paint of everything in it (ADR 0244). The frame (made-frame.html)
// reads a page, copies what is on its list, and asks this for the rest. Nothing here loads, sends or stores anything.

import { nothing, chart as putChart } from "./chart";
import { attribute, sheet } from "./colour";
import { make, type State } from "./dom";
import { choice, note, number, progress, tabs } from "./parts";
import { fromInside, listed, type Named, namedOf, type Rows } from "./rows";
import { table, wideness, widthOf } from "./table";
import { languageOf, moment, momentOf, say, speak } from "./words";

type Copy = (from: Node) => Node | null;
type Drawn = { host: HTMLElement; part: Element; state: State };

const PARTS = new Set("hz-number hz-chart hz-table hz-tabs hz-choice hz-progress hz-note".split(" "));
let named = new Map<string, Named>();
let drawn: Drawn[] = [];
let states = new Map<string, State>();
let used = new Set<string>();
/** The id of the one element that is drawn now; empty for the whole page. */
let scope = "";
let seen = new Map<string, number>();
/** So long, in ms, may one drawing take before the rest of its parts only say so; */
const LONG = 400;
/** but so many are always drawn: a busy computer is no reason to leave a part of an ordinary page out. */
const FEW = 30;
let began = 0;
let parts = 0;

/** A part's own memory: what the person sorted, searched or opened stays when the page is drawn anew. */
function memory(part: Element): State {
  const what = `${part.localName} ${part.id || part.getAttribute("data") || part.getAttribute("title") || ""}`;
  const count = (seen.get(what) ?? 0) + 1;
  seen.set(what, count);
  const key = `${scope}|${what} ${count}`;
  const state = states.get(key) ?? {};
  states.set(key, state);
  used.add(key);
  return state;
}

function put({ host, part, state }: Drawn): void {
  host.replaceChildren();
  const name = part.getAttribute("data");
  const read = name ? named.get(name) : undefined;
  if (name && !read) {
    if (named.size > 0) problem(host, say("noData", { name }));
    else host.append(nothing());
    return;
  }
  const rows: Rows | null = read ?? null;
  const bare = read?.failed && read.rows.length === 0;
  const called = part.getAttribute("title") ?? part.getAttribute("label");
  if (bare && called) host.append(make("h3", { class: "hz-title" }, called));
  const wrong = bare
    ? null
    : host.localName === "hz-chart"
      ? putChart(host, part, rows ?? fromInside(part), state)
      : host.localName === "hz-table"
        ? table(host, part, rows ?? fromInside(part), state)
        : host.localName === "hz-number"
          ? number(host, part, rows)
          : progress(host, part, rows);
  if (wrong) problem(host, wrong);
  if (!read?.failed) return;
  // A reading that failed is said and is never a zero.
  const when = momentOf(read.asOf);
  const line = when && !bare ? say("failedOld", { when: moment(when) }) : say("failed");
  host.append(make("p", { class: "hz-failed" }, `${line}${read.why ? ` ${read.why}` : ""}`));
}
const problem = (host: HTMLElement, words: string) => void host.append(make("p", { class: "hz-failed" }, words));

/** Before a page is drawn: nothing of the last one is left but what the person did in it. */
export function begin(page: Element, into = ""): void {
  scope = into;
  drawn = into ? drawn.filter(({ host }) => host.isConnected) : [];
  seen = new Map();
  used = new Set();
  began = performance.now();
  parts = 0;
  // A part of the page speaks as the page does.
  if (into) return;
  const words = [...page.querySelectorAll("*")].flatMap((one) => [
    ...["title", "label", "placeholder"].map((name) => one.getAttribute(name) ?? ""),
    // What a column is called for people; its name in the data may be of another language.
    ...["columns", "y"].flatMap((name) => listed(one.getAttribute(name)).map(({ title }) => title)),
  ]);
  const plain = page.cloneNode(true) as Element;
  for (const one of plain.querySelectorAll("style, script")) one.remove();
  // The page's own words say its language; only when they don't, the first rows of its data do.
  const shown = [...named.values()].flatMap(({ rows }) => rows.slice(0, 20).flat());
  const language = languageOf(
    `${words.join(" ")} ${plain.textContent}`,
    languageOf(shown.join(" "), navigator.language),
  );
  speak(language);
  document.documentElement.lang = language;
}

/** `<hz-chart … />` is no closed element in HTML and would swallow what follows it: closed here as it was meant. */
export const closed = (html: string): string =>
  html.replace(/<(hz-[a-z]+)((?:[^<>"']|"[^"]*"|'[^']*'){0,2000})\/>/gi, "<$1$2></$1>");

/** Draws a part anew and leaves the person where they were in it: at the same field, at the same letter. */
function again(one: Drawn): void {
  const fields = () => [...one.host.querySelectorAll<HTMLElement>("a, button, input, select, [tabindex]")];
  const at = fields().indexOf(document.activeElement as HTMLElement);
  const field = document.activeElement;
  const letter = at >= 0 && field instanceof HTMLInputElement ? field.selectionStart : null;
  put(one);
  const back = at >= 0 ? fields()[at] : undefined;
  back?.focus({ preventScroll: true });
  if (letter !== null && back instanceof HTMLInputElement) back.setSelectionRange(letter, letter);
}

/** New data; what shows them is drawn anew, and nothing else moves. */
export function data(given: unknown): void {
  named = namedOf(given);
  const start = performance.now();
  const shown = drawn.filter(({ host, part }) => host.isConnected && part.hasAttribute("data"));
  for (const [at, one] of shown.entries()) if (at < FEW || performance.now() - start < LONG) again(one);
}

export const isPart = (name: string): boolean => PARTS.has(name);

/** The part a page asks for. `copy` is the frame's own: whatever stands inside goes through its list. */
export function part(from: Element, copy: Copy): HTMLElement {
  const name = from.localName.toLowerCase();
  const host = document.createElement(name);
  if (from.id) host.id = from.id;
  const state = memory(from);
  if (++parts > FEW && performance.now() - began > LONG) {
    problem(host, say("much"));
    return host;
  }
  if (name === "hz-tabs") tabs(host, from, copy, state);
  else if (name === "hz-choice") choice(host, from, state);
  else if (name === "hz-note")
    note(
      host,
      from,
      [...from.childNodes].map(copy).filter((one) => one !== null),
    );
  else {
    const one = { host, part: from, state };
    drawn.push(one);
    put(one);
  }
  return host;
}

/** After a page is drawn: a plain table gets the scrolling of the kit's, and what is no longer there is forgotten. */
export function finish(room: Element): void {
  for (const key of states.keys()) if (key.startsWith(scope && `${scope}|`) && !used.has(key)) states.delete(key);
  for (const plain of room.querySelectorAll("table"))
    if (!plain.closest(".hz-scroll")) {
      const box = make("div", { class: "hz-scroll" });
      const rows = [...plain.rows].map((row) => [...row.cells]);
      const wide = Math.min(30, rows[0]?.length ?? 0);
      if (rows.length < 500 && rows.every((row) => row.length === rows[0]?.length))
        for (let at = 0; at < wide; at++) {
          const look = widthOf(rows.map((row) => row[at]?.textContent?.trim() ?? ""));
          if (look) for (const row of rows) row[at]?.classList.add(look);
        }
      plain.replaceWith(box);
      box.append(plain);
      box.after(wideness(box));
    }
}

/** For tests: a page nobody has seen yet. */
export function forget(): void {
  named = new Map();
  drawn = [];
  states = new Map();
  seen = new Map();
}

export { attribute, sheet };
