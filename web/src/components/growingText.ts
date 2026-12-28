// An answer while it is written: only what will stay as it is drawn. Half a table's head would show as a line of bars and
// then jump into a table, a lone "-" below a line turns that line into a heading for a moment, and a link shows its
// address until its bracket closes. What is held back is a few characters, and it comes with the next words.

const FENCE = /^ {0,3}(`{3,}|~{3,})/;
/** A line that may become anything: a list's sign, a heading's, a quote's, a rule's or half a fence, with no word yet. */
const ONLY_A_SIGN = /^\s*(?:[-*+]|\d{1,9}[.)]?|#{1,6}|>|[-=*_]{1,}|`{1,2}|~{1,2}|[-*+] \[[ xX]?\]?)\s*$/;
const RULE_OF_TABLE = /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/;

/** Whether the text ends inside a block of code, which shows as it is typed. */
function insideCode(lines: readonly string[]): boolean {
  let open = "";
  for (const line of lines) {
    const sign = FENCE.exec(line)?.[1];
    if (!sign) continue;
    if (!open) open = sign;
    else if (sign[0] === open[0] && sign.length >= open.length && line.trim() === sign) open = "";
  }
  return open !== "";
}

/** The last paragraph with its open signs closed, and without a link, a picture or a sign that is only half there. */
function closed(line: string): string {
  const marks: string[] = [];
  let kept = "";
  let from = 0; // where the last sign that is still open begins, in `kept`
  for (let at = 0; at < line.length; ) {
    const rest = line.slice(at);
    const last = marks.at(-1);
    if (rest[0] === "\\") {
      kept += rest.slice(0, 2);
      at += 2;
      continue;
    }
    const mark = /^(?:`+|\*{1,3}|~~|__)/.exec(rest)?.[0];
    if (mark && (last?.[0] !== "`" || mark === last)) {
      if (mark === last) marks.pop();
      else if (mark[0] === "`" || /^\S/.test(rest.slice(mark.length)) || rest === mark) {
        marks.push(mark);
        from = kept.length;
      }
      kept += mark;
      at += mark.length;
      continue;
    }
    const link = last?.[0] === "`" ? null : /^!?\[/.exec(rest);
    if (link) {
      const whole =
        /^!?\[(?:[^[\]]|\[[^\]]*\])*\](?:\([^()\s]*(?:\([^()\s]*\)[^()\s]*)*(?:\s+"[^"]*")?\)|(?=[^(]))/.exec(rest);
      if (whole) {
        kept += whole[0];
        at += whole[0].length;
        continue;
      }
      // Half a link shows its words; its address was never for the reader.
      const words = /^!?\[([^\]]*)/.exec(rest)?.[1] ?? "";
      kept += words;
      break;
    }
    kept += rest[0];
    at += 1;
  }
  if (marks.length === 0) return kept;
  // A sign that opened with nothing behind it yet is left out; one with words behind it is closed.
  const newest = marks.at(-1) ?? "";
  if (kept.slice(from + newest.length).trim() === "") {
    marks.pop();
    kept = kept.slice(0, from);
  }
  return kept.trimEnd() + marks.reverse().join("");
}

/** `text` as far as it can be drawn without a jump. */
export function growingText(text: string): string {
  const lines = text.split("\n");
  if (insideCode(lines)) return text.replace(/\n[ \t]*[`~]{1,2}$/, "\n");
  const last = lines.at(-1) ?? "";
  // A table grows by whole rows, and is one from its second line on.
  let head = lines.length;
  while (head > 0 && /^\s*\|/.test(lines[head - 1] ?? "")) head -= 1;
  if (head < lines.length - (last === "" ? 1 : 0) && /^\s*\|/.test(last)) {
    const rows = lines.slice(head);
    const complete = rows.length > 2 && RULE_OF_TABLE.test(rows[1] ?? "");
    return lines.slice(0, complete ? -1 : head).join("\n");
  }
  if (last === "") {
    // The head stands alone, with its line ended: still no table.
    let first = lines.length - 1;
    while (first > 0 && /^\s*\|/.test(lines[first - 1] ?? "")) first -= 1;
    const rows = lines.slice(first, -1);
    if (rows.length === 1) return lines.slice(0, first).join("\n");
    return text;
  }
  if (ONLY_A_SIGN.test(last)) return lines.slice(0, -1).join("\n");
  return [...lines.slice(0, -1), closed(last)].join("\n");
}

/** Where a new stretch begins for sure, whatever stood before it: a heading, or a line that begins with a letter. */
const BEGINS = /^(?:#{1,6} |\p{L})/u;

/** `text` in stretches that Markdown reads the same one by one; only the last one changes while it grows. */
export function pieces(text: string): string[] {
  const found: string[] = [];
  let open = "";
  let now: string[] = [];
  for (const line of text.split("\n")) {
    if (!open && now.at(-1) === "" && BEGINS.test(line)) {
      found.push(now.join("\n"));
      now = [];
    }
    const sign = FENCE.exec(line)?.[1];
    if (sign && !open) open = sign;
    else if (sign && sign[0] === open[0] && sign.length >= open.length && line.trim() === sign) open = "";
    now.push(line);
  }
  return [...found, now.join("\n")];
}
