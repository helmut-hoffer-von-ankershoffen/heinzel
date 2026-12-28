// The kit's own words, numbers and dates, in the language of the page they stand in.
export type Language = "de" | "en";

const WORDS = {
  search: { en: "Search this table", de: "In dieser Tabelle suchen" },
  searchHere: { en: "What you type stays in this page.", de: "Was du tippst, bleibt auf dieser Seite." },
  all: { en: "All", de: "Alle" },
  none: { en: "Nothing here yet.", de: "Noch nichts da." },
  noMatch: { en: "Nothing matches.", de: "Nichts passt dazu." },
  range: { en: "{from}–{to} of {all}", de: "{from}–{to} von {all}" },
  before: { en: "Back", de: "Zurück" },
  next: { en: "Next", de: "Weiter" },
  moreColumn: { en: "1 more column", de: "1 weitere Spalte" },
  moreColumns: { en: "{count} more columns", de: "{count} weitere Spalten" },
  firstColumns: { en: "Back to the first columns", de: "Zurück zu den ersten Spalten" },
  chart: { en: "Chart", de: "Diagramm" },
  sum: { en: "Total", de: "Summe" },
  others: { en: "Others", de: "Übrige" },
  showAll: { en: "Show all {count}", de: "Alle {count} zeigen" },
  showFewer: { en: "Show fewer", de: "Weniger zeigen" },
  running: { en: "not over yet", de: "läuft noch" },
  missing: { en: "no value", de: "kein Wert" },
  lowHigh: { en: "Lowest {low}, highest {high}.", de: "Niedrigster Wert {low}, höchster {high}." },
  goal: { en: "Goal: {value}", de: "Ziel: {value}" },
  of: { en: "{done} of {all}", de: "{done} von {all}" },
  before_: { en: "before: {value}", de: "vorher: {value}" },
  failed: { en: "Could not be read.", de: "Konnte nicht gelesen werden." },
  failedOld: {
    en: "Could not be read again. This is from {when}.",
    de: "Konnte nicht neu gelesen werden. Stand: {when}.",
  },
  much: { en: "This is too much for one page.", de: "Das ist zu viel für eine Seite." },
  noData: { en: "There is no data called “{name}”.", de: "Daten mit dem Namen „{name}“ gibt es nicht." },
  noColumn: { en: "There is no column “{name}”.", de: "Eine Spalte „{name}“ gibt es nicht." },
  tabs: { en: "Views", de: "Ansichten" },
  yes: { en: "Yes", de: "Ja" },
  no: { en: "No", de: "Nein" },
} as const;

let language: Language = "en";
export const spoken = (): Language => language;
export function speak(next: Language): void {
  language = next;
}

export function say(key: keyof typeof WORDS, values: Record<string, string | number> = {}): string {
  return WORDS[key][language].replace(/\{(\w+)\}/g, (_, name: string) => String(values[name] ?? ""));
}

const GERMAN =
  /[äöüß]|sch|cht|(?:ung|keit|heit|tag|zeit)(?:en)?\b|\b(?:und|oder|der|die|das|den|ein|eine|nicht|mit|für|von|ist|sind|im|am|pro|je|nach|noch|bis|heute|woche|wochen|jahr|jahre|monat|wert|summe|datum|termine?|ort|preis|betrag|menge|dauer|kategorie|punkte|wer|wie|wo)\b/giu;
const ENGLISH =
  /th|wh|(?:ing|tion|day|ght)s?\b|\b(?:and|or|a|an|of|is|are|on|per|by|to|for|your|my|week|weeks|year|years|month|value|total|date|price|amount|place|item|items|score|who|how|now|left)\b/giu;

/** The language these words are in; when they don't tell, that of the browser. */
export function languageOf(said: string, otherwise: string): Language {
  const text = said.slice(0, 20_000);
  const [german, english] = [text.match(GERMAN)?.length ?? 0, text.match(ENGLISH)?.length ?? 0];
  if (german !== english) return german > english ? "de" : "en";
  return otherwise.toLowerCase().startsWith("de") ? "de" : "en";
}

/** “12,5 €” and “3 h”, but “12%” and “5°C”. */
export function withUnit(value: string, unit: string): string {
  return unit ? `${value}${/^[%°]/.test(unit) && language === "en" ? "" : "\u00a0"}${unit}` : value;
}

export const MONEY = /^(?:[€$£¥]|EUR|USD|GBP|CHF)$/i;

/** A number for people: money to the cent or whole, all else short; `digits` where a column wants them all alike. */
export function numeral(value: number, unit = "", digits?: number): string {
  const cents = MONEY.test(unit.trim()) && !Number.isInteger(value) ? 2 : undefined;
  const least = digits ?? cents ?? 0;
  const most = digits ?? cents ?? (Math.abs(value) >= 1000 ? 0 : 2);
  const shown = { minimumFractionDigits: least, maximumFractionDigits: most };
  return withUnit(new Intl.NumberFormat(language, shown).format(value), unit);
}

/** The number in a text, as a person writes it: “1.234,50 €”, “1,234.5”, “-3 h”; NaN for all else. */
export function numberOf(value: unknown): number {
  if (typeof value === "number") return value;
  if (typeof value !== "string") return Number.NaN;
  const said = value.trim();
  if (said.length > 40) return Number.NaN;
  const found =
    /^(?:[^\d\s\p{L}+\-−.,]{1,3}|EUR|USD|GBP|CHF)?\s*((?:[+\-−]\s*)?\d[\d.,\s\u00a0\u202f']*)([^\d]{0,14})$/u.exec(
      said,
    );
  // “27 Dec” is a day and no 27.
  if (/^(?:jan|feb|m[aä]r|apr|ma(?:i|y)\b|jun|jul|aug|sep|o[ck]t|nov|de[cz])/i.test(found?.[2] ?? ""))
    return Number.NaN;
  const plain = found?.[1]
    ?.replace(/[\s\u00a0\u202f']/g, "")
    .replace("−", "-")
    .replace(/[.,]$/, "");
  if (!plain || /[.,]\d+[.,]\d{1,2}[.,]/.test(plain) || /^\d{1,2}\.\d{1,2}\.\d{2,4}$/.test(plain)) return Number.NaN;
  const [comma, dot] = [plain.lastIndexOf(","), plain.lastIndexOf(".")];
  const thousands = language === "de" ? /^[+-]?\d{1,3}(?:\.\d{3})+$/ : /^[+-]?\d{1,3}(?:,\d{3})+$/;
  if (comma >= 0 && dot >= 0)
    return Number(comma > dot ? plain.replaceAll(".", "").replace(",", ".") : plain.replaceAll(",", ""));
  if (thousands.test(plain)) return Number(plain.replace(/[.,]/g, ""));
  return Number(plain.replace(",", "."));
}

const ISO = /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/;
const GERMAN_DAY = /^(\d{1,2})\.(\d{1,2})\.(\d{4})$/;

/** The moment a text names, or null. A day alone is that day here, not in Greenwich. */
export function momentOf(value: unknown): Date | null {
  if (typeof value !== "string") return null;
  const text = value.trim();
  const german = GERMAN_DAY.exec(text);
  if (german) return new Date(Number(german[3]), Number(german[2]) - 1, Number(german[1]));
  if (!ISO.test(text)) return null;
  const date = new Date(text.length === 10 ? `${text}T00:00` : text.replace(" ", "T"));
  return Number.isNaN(date.getTime()) ? null : date;
}

const format = (date: Date, options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat(language === "de" ? "de-DE" : "en-GB", options).format(date);
const midnight = (date: Date) => date.getHours() === 0 && date.getMinutes() === 0;

export const clock = (date: Date) => format(date, { hour: "2-digit", minute: "2-digit" });
/** In a sentence: “26 Dec 2026, 14:00”. */
export function moment(date: Date): string {
  const day = format(date, { day: "numeric", month: "short", year: "numeric" });
  return midnight(date) ? day : `${day}, ${clock(date)}`;
}

/** Short names for the points below a chart, and the whole ones for who looks closer. */
export function labelsOf(values: readonly unknown[]): { short: string[]; long: string[]; timed: boolean } {
  const dates = values.map(momentOf);
  if (values.length === 0 || !dates.every((date) => date !== null)) {
    const said = values.map((value) => (typeof value === "number" ? String(value) : String(value ?? "")));
    return { short: said, long: said, timed: false };
  }
  const days = new Set(dates.map((date) => date.toDateString())).size;
  const hours = !dates.every(midnight);
  const short = dates.map((date) =>
    hours && days <= 2 ? clock(date) : format(date, { day: "numeric", month: "short" }),
  );
  return { short, long: dates.map(moment), timed: true };
}
