import { beforeEach, describe, expect, it, vi } from "vitest";
import { attribute, begin, closed, data, forget, isPart, part, sheet } from "./index";

const read = (html: string) => new DOMParser().parseFromString(closed(html), "text/html").body;
const copy = (from: Node): Node | null =>
  from instanceof Element && isPart(from.localName) ? part(from, copy) : from.cloneNode(true);

/** Shows a page as the frame does, less the frame's own list of elements. */
function page(html: string): HTMLElement {
  const body = read(html);
  begin(body);
  document.body.replaceChildren(...[...body.childNodes].map(copy).filter((one) => one !== null));
  return document.body;
}
const reading = (rows: object[], more: object = {}) => ({
  rows,
  as_of: "2026-12-26T16:20:00+01:00",
  state: "ok",
  failed_why: "",
  ...more,
});
const texts = (selector: string) => [...document.querySelectorAll(selector)].map((one) => one.textContent);
const press = (selector: string, at = 0) => document.querySelectorAll<HTMLElement>(selector)[at]?.click();

beforeEach(forget);

describe("a table", () => {
  const rows = Array.from({ length: 2000 }, (_, at) => ({
    name: `R${at}`,
    amount: at % 7 === 0 ? null : (at * 37) % 1000,
    kind: at % 2 ? "odd" : "even",
  }));
  const html = `<hz-table data="big" title="All of it" filter="kind"></hz-table>`;

  it("shows ten rows of 2,000 and turns the page", () => {
    data({ big: reading(rows) });
    page(html);
    expect(texts("tbody tr")).toHaveLength(10);
    expect(texts("[role=status]")).toEqual(["1–10 of 2,000"]);
    press(".hz-pager button", 1);
    expect(texts("[role=status]")).toEqual(["11–20 of 2,000"]);
  });

  it("sorts numbers from the largest, then the smallest, then as they came, with empty ones last", () => {
    data({ big: reading(rows.slice(0, 9)) });
    page(html);
    const amounts = () => texts("tbody td:nth-child(2)");
    press("th button", 1);
    expect(amounts()).toEqual(["296", "222", "185", "148", "111", "74", "37", "–", "–"]);
    expect(document.querySelectorAll("th")[1]?.getAttribute("aria-sort")).toBe("descending");
    press("th button", 1);
    expect(amounts()[0]).toBe("37");
    expect(amounts().slice(-2)).toEqual(["–", "–"]);
    press("th button", 1);
    expect(texts("tbody td:first-child")[0]).toBe("R0");
  });

  it("searches and filters, and keeps both when the page is drawn anew or new data come", () => {
    data({ big: reading(rows) });
    page(html);
    const search = document.querySelector("input") as HTMLInputElement;
    search.value = "r199";
    search.dispatchEvent(new Event("input"));
    expect(texts("[role=status]")).toEqual(["1–10 of 11"]);
    const filter = document.querySelector("select") as HTMLSelectElement;
    filter.value = "odd";
    filter.dispatchEvent(new Event("change"));
    expect(texts("[role=status]")).toEqual(["1–6 of 6"]);
    page(html);
    expect(document.querySelector("input")?.value).toBe("r199");
    document.querySelector("input")?.focus();
    data({ big: reading(rows.slice(0, 200)) });
    expect(texts("[role=status]")).toEqual(["1–1 of 1"]);
    expect(document.activeElement?.localName).toBe("input");
  });

  it("asks for no secret: its search is a plain field without autofill", () => {
    data({ big: reading(rows) });
    page(html);
    expect(document.querySelector("input")?.type).toBe("text");
    expect(document.querySelector("input")?.autocomplete).toBe("off");
  });

  it("sums what is shown", () => {
    page(`<hz-table sum="Betrag">Wofür | Betrag
Miete | 1.200,50 €
Kaffee | 3,50 €</hz-table>`);
    expect(texts("tfoot td")).toEqual(["Summe", "1.204,00\u00a0€"]);
  });

  it("knows days and mixed amounts from numbers, and money by the title of its column", () => {
    page(`<hz-table columns="Day, Amount, Price (€)">Day | Amount | Price (€)
Sun 27 Dec | 250 g | 412.5
Sat 2 Jan | 2 heads | 96</hz-table>`);
    expect([...document.querySelectorAll("td")].map((one) => one.className)).toEqual([
      "hz-short",
      "hz-short",
      "hz-number-cell",
      "hz-short",
      "hz-short",
      "hz-number-cell",
    ]);
    expect(texts("td.hz-number-cell")).toEqual(["412.50", "96.00"]);
  });

  it("writes a year as a year", () => {
    page("<hz-table>Year | Visitors\n2025 | 12000\n2026 | 13500</hz-table>");
    expect(texts("tbody td")).toEqual(["2025", "12,000", "2026", "13,500"]);
  });

  it("speaks as its data do, and calls a filter as its column is called", () => {
    data({
      t: reading([
        { date: "2027-01-05", event: "Zahnarzt", place: "Berlin" },
        { date: "2027-01-07", event: "Chorprobe", place: "Erkner" },
      ]),
    });
    page(
      `<hz-table data="t" title="Termine" columns="date: Datum, event: Termin, place: Ort" filter="place"></hz-table>`,
    );
    expect(document.querySelector("option")?.textContent).toBe("Ort: Alle");
  });

  it("stays English over German rows, and follows the rows only when it has no words of its own", () => {
    const rows = reading([{ what: "Miete für die Wohnung", sum: 1200.5 }]);
    data({ t: rows });
    page(
      `<p>What the flat costs per month</p><hz-number label="The total" data="t" column="sum" unit="€"></hz-number>`,
    );
    expect(document.querySelector("b")?.textContent).toMatch(/^1,200\.50/);
    data({ t: rows });
    page(`<hz-number data="t" column="sum" unit="€"></hz-number>`);
    expect(document.querySelector("b")?.textContent).toMatch(/^1\.200,50/);
  });

  it("takes a table written as one", () => {
    page("<hz-table><table><tr><th>Name</th><th>Age</th></tr><tr><td>Mia</td><td>7</td></tr></table></hz-table>");
    expect(texts("tbody td")).toEqual(["Mia", "7"]);
  });
});

describe("what comes in is words", () => {
  const evil = [
    { "<img src=x onerror=alert(1)>": "<img src=x onerror=alert(1)>", ["__proto__" as string]: 1 },
    { "<img src=x onerror=alert(1)>": "<style>*{display:none}</style>" },
  ];
  it.each(["table", "chart", "number", "progress"])("in a hz-%s, also the names of columns", (name) => {
    const given = JSON.parse(
      JSON.stringify({ __evil: reading(evil) })
        .replace("}]", ',"__proto__":"3"}]')
        .replace("__evil", "__proto__"),
    );
    data(given);
    page(`<hz-${name} data="__proto__" title="<b>T</b>" label="<b>L</b>"></hz-${name}>`);
    expect(document.querySelectorAll("img, style, b > b, script, b b")).toHaveLength(0);
    expect(document.body.textContent).toMatch(/<(img|style|b)/);
  });

  it("and a name of data that is not there finds nothing of the browser's own", () => {
    data({ a: reading([{ x: 1 }]) });
    page(`<hz-number data="constructor" label="N"></hz-number>`);
    expect(document.body.textContent).toBe("There is no data called “constructor”.");
  });
});

describe("a chart", () => {
  const hours = [
    { start: "2026-12-26T08:00:00+01:00", merged: 4 },
    { start: "2026-12-26T09:00:00+01:00", merged: 0 },
    { start: "2026-12-26T10:00:00+01:00", merged: null },
    { start: "2026-12-26T11:00:00+01:00", merged: 2, running: true },
  ];

  it("says in words what it shows, with a missing value as missing", () => {
    data({ hours: reading(hours) });
    page(`<hz-chart kind="bar" data="hours" x="start" y="merged" title="Merged by hour"></hz-chart>`);
    const words = document.querySelector("p.hz-unseen")?.textContent ?? "";
    expect(words).toContain("Lowest 0, highest 4.");
    expect(words).toMatch(/: no value, /);
    expect(document.querySelector("[role=group]")?.getAttribute("aria-label")).toBe("Merged by hour");
    expect(document.querySelectorAll("path.hz-running")).toHaveLength(1);
  });

  it("is read point by point with the arrow keys", () => {
    data({ hours: reading(hours) });
    page(`<hz-chart data="hours" x="start" y="merged"></hz-chart>`);
    const figure = document.querySelector(".hz-figure") as HTMLElement;
    figure.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft" }));
    expect(document.querySelector("[role=status]")?.textContent).toMatch(/: 2 \(not over yet\)$/);
    figure.dispatchEvent(new KeyboardEvent("keydown", { key: "Home" }));
    expect(document.querySelector("[role=status]")?.textContent).toMatch(/: 4$/);
  });

  it("draws a gap as a gap: two lines, no zero", () => {
    page(`<hz-chart>Mon: 1
Tue: 2
Wed: –
Thu: 3
Fri: 4</hz-chart>`);
    expect(document.querySelectorAll("polyline")).toHaveLength(2);
  });

  it("stands with one point and with none", () => {
    data({ one: reading([{ day: "Mon", n: 4 }]), none: reading([]) });
    page(`<hz-chart data="one"></hz-chart>`);
    expect(document.querySelectorAll(".hz-dot")).toHaveLength(1);
    page(`<hz-chart data="none"></hz-chart>`);
    expect(document.body.textContent).toBe("Nothing here yet.");
  });

  it("puts what is small in a share together", () => {
    page(
      `<hz-chart kind="share" unit="€">${"Miete Essen Auto Kinder Buch Tee Rest"
        .split(" ")
        .map((name, at) => `${name}: ${100 - at}`)
        .join("\n")} </hz-chart><p>Das ist für heute.</p>`,
    );
    expect(texts(".hz-pieces span")).toEqual(["Miete", "Essen", "Auto", "Kinder", "Buch", "Übrige"]);
  });

  it("reads the title behind a column in every part, and a name with a colon as it is", () => {
    data({ hours: reading(hours), odd: reading([{ "ratio 1:2": 3, "start: Day": "Mon" }]) });
    page(`<hz-chart kind="bar" title="PRs per day" data="hours" x="start: Day" y="merged: Merged"></hz-chart>`);
    expect(document.body.textContent).not.toContain("no column");
    expect(document.querySelector("svg, .hz-bars")).not.toBeNull();
    page(`<hz-number data="hours" column="merged: Merged" of="sum"></hz-number>`);
    expect(document.body.textContent).toBe("6");
    page(`<hz-chart kind="bar" data="odd" x="start: Day" y="ratio 1:2"></hz-chart>`);
    expect(document.body.textContent).toContain("Mon");
    page(`<hz-table data="odd" columns="start: Day, ratio 1:2"></hz-table>`);
    expect(texts("th")).toEqual(["start: Day", "ratio 1:2"]);
  });

  it("names the column that is not there", () => {
    data({ hours: reading(hours) });
    page(`<hz-chart data="hours" y="closed"></hz-chart>`);
    expect(document.body.textContent).toBe("There is no column “closed”.");
  });
});

describe("a reading that failed", () => {
  it("keeps what it had, says from when it is and why, and is never a zero", () => {
    data({ days: reading([{ day: "Mon", n: 4 }], { state: "failed", failed_why: "No answer." }) });
    page(`<hz-number data="days" column="n" label="Merged"></hz-number>`);
    expect(document.querySelector("b")?.textContent).toBe("4");
    expect(document.querySelector(".hz-failed")?.textContent).toMatch(
      /^Could not be read again. This is from .+\. No answer\.$/,
    );
    data({ days: reading([], { state: "failed" }) });
    expect(document.body.textContent).toBe("MergedCould not be read.");
  });
});

describe("the small parts", () => {
  it("a number says how it changed, and whether that is good", () => {
    page(`<hz-number value="2.4" unit="h" label="Wait" was="3.1" good="down"></hz-number>`);
    expect(document.querySelector("small.hz-good")?.textContent).toMatch(/^▼ −0\.7\sh \(before: 3\.1\sh\)$/);
  });

  it("a number says how far it is from a goal", () => {
    data({ kg: reading([{ kg: 82.1 }, { kg: 80.9 }]) });
    page(`<hz-number label="To go" data="kg" column="kg" minus="80" unit="kg"></hz-number>`);
    expect(document.querySelector("b")?.textContent).toMatch(/^0\.9\skg$/);
  });

  it("views change by arrow key, and the open one stays open when the page is drawn anew", () => {
    const html = `<hz-tabs><section title="One"><p>first</p></section><section title="Two"><p>second</p></section></hz-tabs>`;
    page(html);
    document
      .querySelector("[role=tablist]")
      ?.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
    const open = () => [...document.querySelectorAll<HTMLElement>("[role=tabpanel]")].filter((one) => !one.hidden);
    expect(open()[0]?.textContent).toBe("second");
    page(html);
    expect(open()[0]?.textContent).toBe("second");
  });

  it("a choice tells the page's script by name", () => {
    page(`<hz-choice name="span" label="Span" options="Day, Week" value="Week"></hz-choice>`);
    const [day, week] = [...document.querySelectorAll<HTMLInputElement>("input")];
    expect(week?.checked).toBe(true);
    expect(day?.dataset.do).toBe("span");
    expect(day?.value).toBe("Day");
  });

  it("progress says how far, in words too", () => {
    page(`<hz-progress label="Saved" value="640" max="1500" unit="€"></hz-progress>`);
    expect(document.querySelector("[role=progressbar]")?.getAttribute("aria-valuetext")).toMatch(/^640 of 1,500\s€$/);
  });

  it("one that closes itself does not swallow what follows", () => {
    page(`<hz-number value="3" label="A > B"/><p>after</p>`);
    expect(document.querySelector("hz-number p")).toBeNull();
    expect(texts("p")).toEqual(["after"]);
  });
});

describe("a page as long as it can be holds nothing up", () => {
  const spaces = " ".repeat(99_000);
  it.each([
    ["a style of spaces", () => attribute("style", `color:red${spaces}x`, false)],
    ["a style that ends important", () => attribute("style", `color:red${" ".repeat(1_900)}important`, false)],
    ["a sheet without brackets", () => sheet("a".repeat(99_000))],
    ["the longest sheet without brackets", () => sheet("a".repeat(20_000))],
    ["the longest sheet of open comments", () => sheet("/*".repeat(10_000))],
    ["the longest sheet of numbers", () => sheet(`a{font:${"1".repeat(19_900)}}`)],
    ["a number of spaces", () => page(`<hz-number value="1${spaces}abcdefghijklmnopqrstuvwxyz"></hz-number>`)],
    ["a cell of spaces", () => page(`<hz-table>A | B\n1 | 2${spaces}abcdefghijklmnopqrstuvwxyz</hz-table>`)],
    ["a cell of letters", () => page(`<hz-table>A | B\n1 | ${"a".repeat(99_000)}1</hz-table>`)],
    ["names of spaces", () => page(`<hz-table columns="A${spaces}b">A | B\n1 | 2</hz-table>`)],
    ["very many columns", () => page(`<hz-chart y="${"B,".repeat(49_000)}">A | B\n1 | 2</hz-chart>`)],
    ["parts that never close", () => page(`${'<hz-chart "'.repeat(9_000)}`)],
  ])("%s", (_, act) => {
    // The best of three: what counts is the way it takes, not what else the computer does just now.
    const took = [1, 2, 3].map(() => {
      const start = performance.now();
      act();
      return performance.now() - start;
    });
    expect(Math.min(...took)).toBeLessThan(100);
  });
  it("says so when there are more parts than time", () => {
    data({ big: reading(Array.from({ length: 5000 }, (_, at) => ({ a: `word ${at}`, b: at }))) });
    page('<hz-table data="big"></hz-table>'.repeat(400));
    expect(document.body.lastElementChild?.textContent).toBe("This is too much for one page.");
  });
  it("leaves no part of an ordinary page out because the computer is busy", () => {
    let now = 0;
    const clock = vi.spyOn(performance, "now").mockImplementation(() => (now += 1000));
    try {
      data({ big: reading([{ a: "one", b: 1 }]) });
      const number = '<hz-number data="big" column="b"></hz-number>';
      page(`${number.repeat(5)}<hz-choice name="span" label="Span" options="Day, Week" value="Week"></hz-choice>`);
      expect(document.querySelectorAll("input:checked")).toHaveLength(1);
      data({ big: reading([{ a: "one", b: 2 }]) });
      expect(texts("hz-number b")).toEqual(["2", "2", "2", "2", "2"]);
    } finally {
      clock.mockRestore();
    }
  });
});

describe("the paint of a page is the theme's", () => {
  it.each([
    ["color: #1a1a2e", /var\(--ink\)/],
    ["font-family: Comic Sans MS", /^(?!.*Comic)/],
    ["font-size: 11px", /var\(--text-small\)/],
  ])("%s", (given, wanted) => {
    expect(attribute("style", given, false) ?? "").toMatch(wanted);
    expect(sheet(`.a{${given}}`)).toMatch(wanted);
  });
  it("words stay readable on every ground a page paints, and a bar drawn by hand keeps its colour", () => {
    const dark = attribute("style", "background:#1e293b;color:white", false);
    expect(dark).toBe("--hz-solid:var(--ink);background:var(--soft);color:var(--ink)");
    const bright = attribute("style", "background:linear-gradient(135deg,#667eea,#764ba2);color:#fff", false);
    expect(bright).toMatch(
      /^--hz-solid:var\(--series-\d\);background:color-mix\(in srgb, var\(--series-\d\) 16%, var\(--card\)\);color:var\(--ink\)$/,
    );
    expect(sheet(".a{color:var(--mine)}")).toBe(".a{color:color-mix(in srgb, var(--mine) 35%, var(--ink))}");
  });
  it("the page as a whole is hz's, and never as tall as its window", () => {
    expect(sheet("body, html{background:red;--mine:#fff}")).toBe("body, html{--mine:var(--card)}");
    expect(sheet(".a{min-height:100vh;padding:4px}")).toBe(".a{padding:4px}");
  });
  it("reads brackets in brackets, and leaves out what would load", () => {
    expect(sheet('@import "x.css"; @media (min-width:1px){.a{font-size:11px}.b{gap:4px}} .c{gap:2px}')).toBe(
      "@media (min-width:1px){.a{font-size:var(--text-small)}.b{gap:4px}}.c{gap:2px}",
    );
    expect(attribute("style", "color:red ! IMPORTANT", false)).toMatch(/ !important$/);
  });
  it("and hz's own names can't be set by a page", () => {
    expect(sheet(":root{--ink:red;--mine:4px}")).not.toMatch(/--ink\s*:/);
  });
});
