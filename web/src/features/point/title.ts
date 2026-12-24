/** The server takes a title of this many characters. */
const LENGTH = 80;

/** The issue's title: the first sentence of what the person wrote, cut between words. Shown before it is sent. */
export function titleOf(text: string): string {
  const words = text.trim();
  const end = words.search(/[.!?]\s|\n/);
  const sentence = (end < 0 ? words : words.slice(0, end + 1)).replace(/\s+/g, " ").trim();
  if (!/[\p{L}\p{N}]/u.test(sentence)) return "";
  const letters = [...sentence];
  if (letters.length <= LENGTH) return sentence.replace(/\.$/, "");
  const cut = letters.slice(0, LENGTH - 1).join("");
  const whole = cut.includes(" ") ? cut.slice(0, cut.lastIndexOf(" ")) : cut;
  return `${whole.replace(/[ ,;:-]+$/, "")}…`;
}
