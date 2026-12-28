/** `words` in `text` at `at`, with a space where one is missing, and where the caret stands after them. */
export function insertAt(text: string, at: number, words: string): { text: string; caret: number } {
  const before = text.slice(0, at);
  const after = text.slice(at);
  const lead = before && !/[\s([{"„“‘'/-]$/.test(before) ? " " : "";
  const tail = after && !/^[\s.,;:!?)\]}"“”’'…]/.test(after) ? " " : "";
  const put = `${lead}${words}`;
  return { text: `${before}${put}${tail}${after}`, caret: before.length + put.length };
}
