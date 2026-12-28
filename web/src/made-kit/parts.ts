// The small parts: a number, how far something is, a note, views to change between, and a choice.
import { fresh, make, type State } from "./dom";
import { type Cell, listed, placeOf, type Rows } from "./rows";
import { moment, momentOf, numberOf, numeral, say, withUnit } from "./words";

/** The one value a part shows of all rows: the last, or what `of` asks for. */
export function oneOf(part: Element, rows: Rows): Cell | string[] {
  const name = listed(part.getAttribute("column") ?? part.getAttribute("y"), rows)[0]?.name ?? "";
  const at = name
    ? placeOf(rows, name)
    : rows.columns.findIndex((_, place) => rows.rows.some((row) => !Number.isNaN(numberOf(row[place]))));
  if (name && at < 0) return [name];
  const cells = rows.rows.map((row) => row[Math.max(0, at)] ?? null);
  const numbers = cells.map(numberOf).filter(Number.isFinite);
  const sum = numbers.reduce((all, one) => all + one, 0);
  switch ((part.getAttribute("of") ?? "last").toLowerCase()) {
    case "first":
      return cells[0] ?? null;
    case "sum":
      return numbers.length > 0 ? sum : null;
    case "average":
      return numbers.length > 0 ? sum / numbers.length : null;
    case "min":
      return numbers.length > 0 ? Math.min(...numbers) : null;
    case "max":
      return numbers.length > 0 ? Math.max(...numbers) : null;
    case "count":
      return rows.rows.length;
    default:
      return cells.at(-1) ?? null;
  }
}

const words = (value: Cell, unit: string) => {
  if (value === null || value === "") return "–";
  if (typeof value === "number") return numeral(value, unit);
  const date = momentOf(value);
  return date ? moment(date) : withUnit(value, unit);
};

export function number(host: HTMLElement, part: Element, rows: Rows | null): string | null {
  const label = part.getAttribute("label") ?? part.getAttribute("title") ?? "";
  const unit = part.getAttribute("unit") ?? "";
  const typed = part.getAttribute("value") ?? (part.textContent ?? "").trim();
  const read = rows ? oneOf(part, rows) : /^-?\d+(?:\.\d+)?$/.test(typed) ? Number(typed) : typed;
  if (Array.isArray(read)) return say("noColumn", { name: read[0] ?? "" });
  // How far it is from a goal: a page can't work that out itself without a script. 80.9 less 80 is 0.9 and no 0.9000000000000057.
  const [from, less] = [numberOf(read), numberOf(part.getAttribute("minus") ?? "")];
  const value = Number.isFinite(from) && Number.isFinite(less) ? Number((from - less).toFixed(6)) : read;
  if (label) host.append(make("span", { class: "hz-label" }, label));
  host.append(make("b", {}, words(value, unit)));
  const was = part.getAttribute("was");
  const [now, then] = [numberOf(value), numberOf(was ?? "")];
  if (was && Number.isFinite(now) && Number.isFinite(then)) {
    const more = now - then;
    const good = part.getAttribute("good");
    const mood = !good || more === 0 ? "" : (good === "up") === more > 0 ? "hz-good" : "hz-bad";
    host.append(
      make(
        "small",
        { class: mood || null },
        `${more > 0 ? "▲ +" : more < 0 ? "▼ −" : "= "}${numeral(Math.abs(more), unit)} (${say("before_", { value: numeral(then, unit) })})`,
      ),
    );
  }
  const note = part.getAttribute("note");
  if (note) host.append(make("small", {}, note));
  return null;
}

export function progress(host: HTMLElement, part: Element, rows: Rows | null): string | null {
  const value = rows ? oneOf(part, rows) : part.getAttribute("value");
  if (Array.isArray(value)) return say("noColumn", { name: value[0] ?? "" });
  const label = part.getAttribute("label") ?? part.getAttribute("title") ?? (part.textContent ?? "").trim();
  const unit = part.getAttribute("unit") ?? "";
  const done = numberOf(value);
  const whole = numberOf(part.getAttribute("max") ?? "100") || 100;
  if (!Number.isFinite(done)) {
    host.append(...(label ? [make("span", { class: "hz-label" }, label)] : []), make("span", {}, say("missing")));
    return null;
  }
  const share = Math.max(0, Math.min(1, done / whole));
  const plain = part.hasAttribute("max") && whole !== 100;
  const said = plain
    ? withUnit(say("of", { done: numeral(done), all: numeral(whole) }), unit)
    : numeral(done, unit || "%");
  const id = fresh("label");
  host.append(
    make("span", { id }, label),
    make("b", {}, said),
    make(
      "div",
      {
        role: "progressbar",
        "aria-labelledby": label ? id : null,
        "aria-valuemin": 0,
        "aria-valuemax": whole,
        "aria-valuenow": done,
        "aria-valuetext": said,
      },
      make("i", { style: `width:${(100 * share).toFixed(1)}%` }),
    ),
  );
  return null;
}

const NOTES = { good: "✓", warn: "!", bad: "×", info: "i" } as const;
export function note(host: HTMLElement, part: Element, inside: readonly Node[]): void {
  const said = (part.getAttribute("kind") ?? "info").toLowerCase();
  const kind = /good|ok|success|erfolg/.test(said)
    ? "good"
    : /warn/.test(said)
      ? "warn"
      : /bad|error|danger|fehler/.test(said)
        ? "bad"
        : "info";
  host.setAttribute("data-kind", kind);
  const title = part.getAttribute("title");
  host.append(
    make("i", { "aria-hidden": "true" }, NOTES[kind]),
    make("div", {}, title && make("b", {}, title), ...inside),
  );
}

export function tabs(host: HTMLElement, part: Element, copy: (from: Node) => Node | null, state: State): void {
  const views = [...part.children].map((view, at) => ({
    title: view.getAttribute("title") ?? view.getAttribute("label") ?? String(at + 1),
    inside: [...view.childNodes].map(copy).filter((one) => one !== null),
  }));
  if (views.length === 0) return;
  const chosen = views.findIndex(({ title }) => title === state.view);
  const buttons = views.map(({ title }, at) =>
    make(
      "button",
      { type: "button", role: "tab", id: fresh("tab"), "aria-controls": fresh("view"), click: () => put(at) },
      title,
    ),
  );
  const panels = views.map(({ inside }, at) =>
    make(
      "div",
      { role: "tabpanel", id: buttons[at]?.getAttribute("aria-controls"), "aria-labelledby": buttons[at]?.id },
      ...inside,
    ),
  );
  const put = (at: number) => {
    state.view = views[at]?.title;
    buttons.forEach((button, place) => {
      button.setAttribute("aria-selected", String(place === at));
      button.tabIndex = place === at ? 0 : -1;
    });
    panels.forEach((panel, place) => {
      panel.hidden = place !== at;
    });
  };
  const list = make("div", { role: "tablist", "aria-label": part.getAttribute("label") ?? say("tabs") }, ...buttons);
  list.addEventListener("keydown", (event) => {
    const now = buttons.findIndex((button) => button.getAttribute("aria-selected") === "true");
    const to = { ArrowRight: now + 1, ArrowLeft: now - 1, Home: 0, End: buttons.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    const at = (to + buttons.length) % buttons.length;
    put(at);
    buttons[at]?.focus();
  });
  host.append(list, ...panels);
  put(Math.max(0, chosen));
}

/** One of a few, for the page's own script: it hears `on(name, value => …)`. */
export function choice(host: HTMLElement, part: Element, state: State): void {
  const name = part.getAttribute("name") ?? part.getAttribute("data-do") ?? "choice";
  const label = part.getAttribute("label") ?? part.getAttribute("title") ?? "";
  const options = (
    part.getAttribute("options") ?? [...part.querySelectorAll("option")].map((one) => one.textContent).join(",")
  )
    .split(/[,|]/, 50)
    .map((one) => one.trim())
    .filter(Boolean);
  const group = fresh("choice");
  const value = String(state.value ?? part.getAttribute("value") ?? options[0] ?? "");
  host.setAttribute("role", "radiogroup");
  if (label) host.setAttribute("aria-label", label);
  if (label) host.append(make("span", { class: "hz-label", "aria-hidden": "true" }, label));
  host.append(
    ...options.map((option) =>
      make(
        "label",
        {},
        make("input", {
          type: "radio",
          name: group,
          value: option,
          checked: option === value,
          "data-do": name,
          change: () => {
            state.value = option;
          },
        }),
        make("span", {}, option),
      ),
    ),
  );
}
