// Links from a note to files (ADR 0266): hz says which file each is and how it is now; here they lead to its place in
// that list, for NoteFiles to draw. What hz doesn't name as a file stays as it is.
import type { NoteFile } from "./queries";

const AT = "/heinzel/note-file/";
/** Code | `![[name|words]]` | `![words](way)`, as `_note_file_links.py` reads them. */
const LINK =
  /```[\s\S]*?(?:```|$)|`[^`\n]*`|(!?)\[\[([^[\]\n|]+)(?:\|([^[\]\n]*))?\]\]|(!?)\[([^[\]\n]{0,300})\]\((?:<([^<>\n]{1,3000})>|([^()<>\s]{1,3000}))(?:[ \t]+"[^"\n]*")?\)/g;
const WIDTH = /^\d+(?:x\d+)?$/;

const plain = (words: string) => words.replace(/[[\]\\]/g, "\\$&");
const nameOf = (path: string) => path.split("/").at(-1) ?? path;

type Drawn = { shows: boolean; typed: boolean; named: string; words: string };
const drawnWith = (text: string, one: (link: Drawn) => string | null) =>
  text.replace(LINK, (whole, embed, name, given, shows, said, blanks, way) => {
    if (name !== undefined) {
      const words = given?.trim() ?? "";
      return one({ shows: embed === "!", typed: true, named: name, words: WIDTH.test(words) ? "" : words }) ?? whole;
    }
    const named = blanks ?? way;
    return named === undefined
      ? whole
      : (one({ shows: shows === "!", typed: false, named, words: said.trim() }) ?? whole);
  });

/** `text` with each link to a file leading to that file in `files`. */
export function withFiles(text: string, files: readonly NoteFile[]): string {
  const at = new Map(files.map((file, number) => [file.named, number]));
  return drawnWith(text, ({ shows, named, words }) => {
    const number = at.get(named);
    const file = number === undefined ? undefined : files[number];
    if (!file) return null;
    return `${shows ? "!" : ""}[${plain(words || nameOf(file.path))}](${AT}${number})`;
  });
}

/** Which of the note's files an address made here leads to. */
export const fileAt = (href: string | undefined, files: readonly NoteFile[]): NoteFile | undefined =>
  href?.startsWith(AT) ? files[Number(href.slice(AT.length))] : undefined;

const TO_FILES = /^(?:\.\.\/)+Files\//;
const IN_BRACKETS = /^\/?Files\/|\.(?!md$)[a-z0-9]{2,5}$/i;

/** `text` with only the words of each link to a file, where no list of files is at hand. */
export const fileWords = (text: string): string =>
  drawnWith(text, ({ typed, named, words }) =>
    (typed ? IN_BRACKETS : TO_FILES).test(named.trim()) ? words || nameOf(named.trim()) : null,
  );
