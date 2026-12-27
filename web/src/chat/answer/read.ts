// What a Heinzel writes into a fenced block to show it as a widget: a few lines a person could read as they are. What
// does not fit is no widget, and stands there as the text it is.

export type Draft = { to: string; about: string; text: string };

const FIELD = /^\s*(to|subject|title)\s*:\s*(.*)$/i;

/** A text to be used elsewhere: `To:` and `Subject:` (or `Title:`) in front if it has them, then its words. */
export function readDraft(block: string): Draft {
  const lines = block.replace(/\s+$/, "").split("\n");
  const found: Draft = { to: "", about: "", text: "" };
  let at = 0;
  for (; at < lines.length; at++) {
    const field = FIELD.exec(lines[at] ?? "");
    if (!field) break;
    found[field[1]?.toLowerCase() === "to" ? "to" : "about"] = field[2]?.trim() ?? "";
  }
  found.text = lines.slice(at).join("\n").trim();
  return found;
}

/** The person's own mail app with the letter in it; nothing is sent by it. */
export function mailLink({ to, about, text }: Draft): string | null {
  if (!to && !about) return null;
  const fields = [
    ["subject", about],
    ["body", text.replace(/\n/g, "\r\n")],
  ].filter(([, value]) => value);
  const address = to.split(/[,;]\s*/).filter((one) => /^[^\s@?&]+@[^\s@?&]+$/.test(one));
  const query = fields.map(([name, value]) => `${name}=${encodeURIComponent(value ?? "")}`).join("&");
  return `mailto:${address.map(encodeURIComponent).join(",").replaceAll("%40", "@")}?${query}`;
}

export type Numbers = { title: string; unit: string; points: { label: string; value: number }[] };

const SETTING = /^\s*(title|unit)\s*:\s*(.*)$/i;
const POINT = /^\s*[-*]?\s*(.+?)\s*[:|=]\s*(-?\d[\d.,\u2009\u202f' ]*)\s*(\S{0,12})\s*$/;
export const MOST_POINTS = 400;

/** `1,234.5`, `1.234,5` or `7,5` as a number: the last sign parts the decimals, unless three digits follow it. */
function numberOf(text: string): number {
  const bare = text.replace(/[\u2009\u202f' ]/g, "");
  const last = Math.max(bare.lastIndexOf(","), bare.lastIndexOf("."));
  if (last < 0) return Number(bare);
  const signs = bare.match(/[.,]/g) ?? [];
  const thousands = bare.length - last === 4 && (bare[last] === "," || signs.length > 1);
  if (thousands && new Set(signs).size === 1) return Number(bare.replace(/[.,]/g, ""));
  return Number(`${bare.slice(0, last).replace(/[.,]/g, "")}.${bare.slice(last + 1)}`);
}

/** Numbers with a word each, `Mon: 7.5`; null when it is not that. `writing`: the last line may be half there. */
export function readNumbers(block: string, writing = false): Numbers | null {
  const lines = block.split("\n").slice(0, writing ? -1 : undefined);
  const found: Numbers = { title: "", unit: "", points: [] };
  for (const line of lines) {
    if (!line.trim()) continue;
    const setting = SETTING.exec(line);
    if (setting) {
      found[setting[1]?.toLowerCase() as "title" | "unit"] = setting[2]?.trim() ?? "";
      continue;
    }
    const point = POINT.exec(line);
    const value = point ? numberOf(point[2] ?? "") : Number.NaN;
    if (!point || !Number.isFinite(value)) return null;
    found.unit ||= point[3] ?? "";
    found.points.push({ label: point[1] ?? "", value });
  }
  return found.points.length > MOST_POINTS || (!writing && found.points.length < 2) ? null : found;
}
