// An answer as it is pasted elsewhere: the words, without the signs that only Markdown reads.
/** A picture from the web that hz keeps: its words, and the link to where it is from. */
const PICTURE = /!\[([^\]]*)\]\(picture:f-[^\s)]*(?:\s+"([^"]*)")?\)/g;
export const picturesInWords = (text: string): string =>
  text.replace(PICTURE, (_, words: string, source?: string) =>
    [words, source && `(${source})`].filter(Boolean).join(" "),
  );
const WIDGET = /^(`{3,}|~{3,})(?:draft|letter|chart|curve|bars)[ \t]*\n([\s\S]*?)\n\1[ \t]*$/gm;

export function plainText(text: string): string {
  return picturesInWords(text)
    .replace(WIDGET, "$2")
    .split(/(^```[\s\S]*?^```[ \t]*$)/m)
    .map((part, at) =>
      at % 2
        ? part.replace(/^```[^\n]*\n|\n?```[ \t]*$/g, "")
        : part
            .replace(/^#{1,6} +/gm, "")
            .replace(
              /^(\s*)[-*+] \[( |x|X)\] /gm,
              (_, indent: string, sign: string) => `${indent}${sign === " " ? "☐" : "☑"} `,
            )
            .replace(/^(\s*)[*+] /gm, "$1- ")
            .replace(/(\*\*|__)(?=\S)([\s\S]*?\S)\1/g, "$2")
            .replace(/!?\[([^\]]+)\]\((\S+?)\)/g, (_, words: string, href: string) =>
              words === href ? href : `${words} (${href})`,
            ),
    )
    .join("")
    .trim();
}
