// Text that a person says yes to, or lets a Heinzel read, exactly as it is: with every character that nobody would see.

/** Characters that draw nothing, or turn the reading direction round. */
const UNSEEN = /[\p{Cc}\p{Cf}\p{Co}\p{Zl}\p{Zp}\u00a0\u115f\u1160\u2000-\u200a\u202f\u205f\u3000\u3164\uffa0]/gu;

/** `text` with every character nobody would see written out, so that what is approved is what is read. */
export const seen = (text: string): string =>
  text.replace(UNSEEN, (char) => `\\u{${(char.codePointAt(0) ?? 0).toString(16)}}`);

/** The same for a text of several lines. */
export const lines = (text: string): string => text.split("\n").map(seen).join("\n");

/** `/Users/ada/blog` as `~/blog`; another folder as it is. */
export function shortFolder(folder: string, home: string | undefined): string {
  if (!home || home === "/") return folder;
  if (folder === home) return "~";
  return folder.startsWith(`${home}/`) ? `~${folder.slice(home.length)}` : folder;
}
