// A table that can be sorted, searched, filtered and turned page by page, in the look of the table in an answer
// (web/src/components/Prose.tsx): a narrow first column stays in view, and a button says how many columns are behind.
import { atWidth, fresh, make, type State } from "./dom";
import { type Cell, listed, numeric, placeOf, type Rows, unitIn } from "./rows";
import { MONEY, moment, momentOf, numberOf, numeral, say, spoken } from "./words";

const PAGE = 10;
/** From so many rows on a table has a search of its own. */
const LONG = 10;
const MOST_CHOICES = 30;
const NO = /^(?:no|false|off|none|nein|aus|0)$/i;

type Column = {
  at: number;
  title: string;
  numbers: boolean;
  digits?: number | undefined;
  unit: string;
  look: string | null;
};
type Sorted = { at: number; down: boolean } | null;

/** In place of digits: a year is written 2026 and never 2,026. */
const YEAR = -1;
const years = (title: string, cells: readonly Cell[]) =>
  /year|jahr/i.test(title) && cells.every((cell) => cell === null || (Number(cell) > 1000 && Number(cell) < 3000));

/** So many digits behind the point has every number of a column, two at most. */
const digitsOf = (cells: readonly Cell[], unit: string) => {
  const most = cells.reduce<number>((most, cell) => {
    const number = numberOf(cell);
    return Number.isFinite(number) ? Math.max(most, Math.min(2, String(number).split(".")[1]?.length ?? 0)) : most;
  }, 0);
  return most > 0 && MONEY.test(unit) ? 2 : most;
};
/** What stands behind the numbers of a column, such as €, or in its title: “Betrag (€)”. */
const unitOf = (cells: readonly Cell[]) => cells.map(unitIn).find(Boolean) ?? "";
const moneyIn = (title: string) => /[€$£¥]|\b(?:EUR|USD|GBP|CHF)\b/i.exec(title)?.[0] ?? "";

const shownAs = (value: Cell, digits?: number): string => {
  if (value === null || value === "") return "–";
  if (typeof value === "number") return digits === YEAR ? String(value) : numeral(value, "", digits);
  if (digits !== undefined && digits !== YEAR && /^-?\d+(?:\.\d+)?$/.test(value))
    return numeral(Number(value), "", digits);
  const date = /^\d{4}-/.test(value) ? momentOf(value) : null;
  if (date) return moment(date);
  return value === "true" ? say("yes") : value === "false" ? say("no") : value;
};

/** Short words stay on one line; only a column with very long ones may part them. */
export const widthOf = (cells: readonly Cell[]): string | null => {
  const words = cells.map((cell) => shownAs(cell));
  if (words.every((one) => one.length <= 16)) return "hz-short";
  return words.some((one) => one.split(/[\s-]/).some((word) => word.length > 18)) ? "hz-long" : null;
};

/** By number, by date, or as a person sorts words; what is empty comes last, whichever way. */
function compare(column: Column, down: boolean) {
  const words = new Intl.Collator(spoken(), { numeric: true, sensitivity: "base" });
  const worth = (value: Cell) => momentOf(value)?.getTime() ?? (column.numbers ? numberOf(value) : Number.NaN);
  return (a: Cell[], b: Cell[]) => {
    const [one, other] = [a[column.at] ?? null, b[column.at] ?? null];
    if (one === null || other === null) return one === other ? 0 : one === null ? 1 : -1;
    const [x, y] = [worth(one), worth(other)];
    const order = Number.isFinite(x) && Number.isFinite(y) ? x - y : words.compare(String(one), String(other));
    return down ? -order : order;
  };
}

export function table(host: HTMLElement, part: Element, rows: Rows, state: State): string | null {
  const title = part.getAttribute("title") ?? part.getAttribute("label") ?? "";
  const named = listed(part.getAttribute("columns"), rows);
  const missing = named.find(({ name }) => placeOf(rows, name) < 0);
  // Names for columns that have none are welcome; a wrong name is said.
  const nameless = rows.columns.every((name) => name === "");
  if (missing && !nameless) return say("noColumn", { name: missing.name });
  const columns: Column[] = (
    named.length > 0 && !nameless
      ? named.map(({ name, title: called }) => ({ at: placeOf(rows, name), title: called }))
      : rows.columns.map((name, at) => ({ at, title: name || named[at]?.title || "" }))
  ).map((column) => {
    const cells = rows.rows.map((row) => row[column.at] ?? null);
    const numbers = numeric(cells);
    return {
      ...column,
      numbers,
      look: numbers ? "hz-number-cell" : widthOf(cells),
      digits: years(column.title, cells)
        ? YEAR
        : numbers
          ? digitsOf(cells, unitOf(cells) || moneyIn(column.title))
          : undefined,
      unit: numbers ? unitOf(cells) : "",
    };
  });
  const heading = fresh("title");
  if (title) host.append(make("h3", { class: "hz-title", id: heading }, title));
  if (columns.length === 0 || rows.rows.length === 0) {
    host.append(make("p", { class: "hz-nothing" }, say("none")));
    return null;
  }

  const [by = "", way = ""] = (part.getAttribute("sort") ?? "").trim().split(/\s+(?=\S+$)|\s*:\s*/);
  const first = [part.getAttribute("sort") ?? "", by].map((name) => placeOf(rows, name)).find((at) => at >= 0);
  if (state.sorted === undefined)
    state.sorted = first === undefined ? null : { at: first, down: /^(?:desc|down|ab)/i.test(way) };
  const size = Math.max(1, Math.min(100, Number.parseInt(part.getAttribute("page") ?? "", 10) || PAGE));
  const searches = part.hasAttribute("search") ? !NO.test(part.getAttribute("search") ?? "") : rows.rows.length > LONG;
  const filters = listed(part.getAttribute("filter"), rows).flatMap(({ name, title: said }) => {
    const at = placeOf(rows, name);
    const called = said === name ? (columns.find((column) => column.at === at)?.title ?? said) : said;
    const values = [...new Set(rows.rows.map((row) => shownAs(row[at] ?? null)))];
    return at < 0 || values.length < 2 || values.length > MOST_CHOICES ? [] : [{ at, called, values }];
  });
  state.chosen ??= {};
  const chosen = state.chosen as Record<number, string>;
  const words = rows.rows.map((row) =>
    row
      .map((cell) => shownAs(cell))
      .join(" | ")
      .toLocaleLowerCase(spoken()),
  );

  const body = make("tbody");
  const told = make("span", { role: "status" });
  const heads = columns.map((column) => {
    const press = make("button", { type: "button", click: () => turn(column) }, column.title || "\u00a0");
    press.append(make("i", { "aria-hidden": "true" }));
    return make("th", { scope: "col", class: column.look }, press);
  });
  const total = part.getAttribute("sum")
    ? listed(part.getAttribute("sum"), rows).map(({ name }) => placeOf(rows, name))
    : [];
  const foot = make("tfoot");
  const grid = make(
    "table",
    { "aria-labelledby": title ? heading : null },
    make("thead", {}, make("tr", {}, ...heads)),
    body,
    total.length > 0 && foot,
  );
  const box = make("div", { class: "hz-scroll" }, grid);
  const back = make("button", { type: "button", click: () => put(Number(state.page ?? 0) - 1) }, say("before"));
  const next = make("button", { type: "button", click: () => put(Number(state.page ?? 0) + 1) }, say("next"));
  const pager = make("div", { class: "hz-pager" }, told, back, next);

  let found: Cell[][] = [];
  const find = () => {
    const wanted = String(state.search ?? "")
      .toLocaleLowerCase(spoken())
      .split(/\s+/)
      .filter(Boolean);
    found = rows.rows.filter(
      (row, at) =>
        wanted.every((word) => words[at]?.includes(word)) &&
        filters.every((filter) => !chosen[filter.at] || shownAs(row[filter.at] ?? null) === chosen[filter.at]),
    );
    const sorted = state.sorted as Sorted;
    const column = sorted && columns.find(({ at }) => at === sorted.at);
    if (sorted && column) found = found.toSorted(compare(column, sorted.down));
    heads.forEach((head, place) => {
      const mine = sorted?.at === columns[place]?.at;
      head.setAttribute("aria-sort", mine ? (sorted?.down ? "descending" : "ascending") : "none");
    });
    if (total.length > 0)
      foot.replaceChildren(
        make(
          "tr",
          {},
          ...columns.map(({ at, look, digits, unit }, place) => {
            const sum = found.reduce((all, row) => all + (numberOf(row[at]) || 0), 0);
            const text = total.includes(at)
              ? numeral(sum, unit, Math.max(0, digits ?? 0))
              : place === 0
                ? say("sum")
                : "";
            return make("td", { class: look }, text);
          }),
        ),
      );
  };
  const put = (page: number) => {
    const pages = Math.max(1, Math.ceil(found.length / size));
    const at = Math.max(0, Math.min(pages - 1, page));
    state.page = at;
    const here = found.slice(at * size, (at + 1) * size);
    body.replaceChildren(
      ...here.map((row) =>
        make(
          "tr",
          {},
          ...columns.map(({ at: column, look, digits }) =>
            make("td", { class: look }, shownAs(row[column] ?? null, digits)),
          ),
        ),
      ),
      ...(here.length === 0 ? [make("tr", {}, make("td", { colspan: columns.length }, say("noMatch")))] : []),
    );
    told.textContent = say("range", {
      from: numeral(found.length === 0 ? 0 : at * size + 1),
      to: numeral(Math.min(found.length, (at + 1) * size)),
      all: numeral(found.length),
    });
    back.disabled = at === 0;
    next.disabled = at === pages - 1;
    pager.hidden = rows.rows.length <= size && !searches && filters.length === 0;
    back.hidden = next.hidden = pages === 1;
  };
  const again = () => {
    find();
    put(0);
  };
  /** Up, then down, then as it came; numbers begin with the largest. */
  const turn = ({ at, numbers }: Column) => {
    const sorted = state.sorted as Sorted;
    const mine = sorted?.at === at ? sorted : null;
    state.sorted = !mine ? { at, down: numbers } : mine.down === numbers ? { at, down: !numbers } : null;
    again();
  };

  const tools = make("div", { class: "hz-tools" });
  if (searches)
    tools.append(
      make("input", {
        type: "text",
        // Its words stay in this page: they only choose among the rows below it.
        placeholder: say("search"),
        title: say("searchHere"),
        "aria-label": [title, say("search"), say("searchHere")].filter(Boolean).join(". "),
        autocomplete: "off",
        spellcheck: "false",
        value: String(state.search ?? ""),
        input: (event) => {
          state.search = (event.target as HTMLInputElement).value.slice(0, 200);
          again();
        },
      }),
    );
  for (const { at, called, values } of filters) {
    const choice = make(
      "select",
      {
        "aria-label": called,
        change: (event) => {
          chosen[at] = (event.target as HTMLSelectElement).value;
          again();
        },
      },
      make("option", { value: "" }, `${called}: ${say("all")}`),
      ...values
        .toSorted(new Intl.Collator(spoken(), { numeric: true }).compare)
        .map((value) => make("option", { value, selected: chosen[at] === value }, value)),
    );
    tools.append(choice);
  }
  if (tools.childElementCount > 0) host.append(tools);
  host.append(box, wideness(box), pager);
  find();
  put(Number(state.page ?? 0));
  return null;
}

/** The button that says how many columns stand behind the right edge, and goes there. */
export function wideness(box: HTMLElement): HTMLElement {
  const go = make("button", { type: "button", class: "hz-behind", hidden: true });
  let behind = 0;
  const count = () => {
    const wide = box.scrollWidth > box.clientWidth + 1;
    const cells = [...box.querySelectorAll<HTMLElement>("tr:first-child > *")].filter(
      (cell, _, all) => cell.parentElement === all[0]?.parentElement,
    );
    const first = cells[0]?.offsetWidth ?? 0;
    box.classList.toggle("hz-stays", wide && first < box.clientWidth * 0.4);
    if (wide) box.tabIndex = 0;
    else box.removeAttribute("tabindex");
    const edge = box.getBoundingClientRect().left + box.clientWidth + 1;
    behind = cells.filter((cell) => cell.getBoundingClientRect().right > edge).length;
    go.hidden = !wide;
    go.textContent =
      behind === 0
        ? `← ${say("firstColumns")}`
        : `${behind === 1 ? say("moreColumn") : say("moreColumns", { count: behind })} →`;
  };
  go.addEventListener("click", () => {
    const first = box.classList.contains("hz-stays") ? (box.querySelector<HTMLElement>("th, td")?.offsetWidth ?? 0) : 0;
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const left = behind > 0 ? box.scrollLeft + box.clientWidth - first : 0;
    box.scrollTo({ left, behavior: calm ? "auto" : "smooth" });
  });
  box.addEventListener("scroll", count, { passive: true });
  atWidth(box, count);
  const inside = box.firstElementChild;
  if (inside) atWidth(inside, count);
  return go;
}
