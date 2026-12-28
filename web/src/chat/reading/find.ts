// Finds words in a text as it is drawn, also across bold and links, and marks them without touching the text: the marks
// are the browser's own (CSS Custom Highlight), so what React drew stays as it is.
const ALL = "reading-found";
const NOW = "reading-found-now";

/** Every place where `words` stand in `inside`, in reading order; capitals don't matter. */
export function placesOf(inside: HTMLElement, words: string): Range[] {
  const wanted = words.toLowerCase();
  if (!wanted) return [];
  const walker = document.createTreeWalker(inside, NodeFilter.SHOW_TEXT);
  const nodes: { node: Text; from: number }[] = [];
  let text = "";
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    nodes.push({ node: node as Text, from: text.length });
    text += (node as Text).data;
  }
  // A capital that has another length as a small letter would move every place behind it.
  const small = text.toLowerCase();
  const held = small.length === text.length ? small : text;
  const found: Range[] = [];
  const spot = (at: number) => {
    const last = nodes.findLastIndex(({ from }) => from <= at);
    const { node, from } = nodes[last] as (typeof nodes)[number];
    return { node, offset: at - from };
  };
  for (let at = held.indexOf(wanted); at >= 0; at = held.indexOf(wanted, at + wanted.length)) {
    const range = document.createRange();
    const [begin, end] = [spot(at), spot(at + wanted.length - 1)];
    range.setStart(begin.node, begin.offset);
    range.setEnd(end.node, end.offset + 1);
    found.push(range);
  }
  return found;
}

/** Marks them all and the one that is looked at; without any it takes the marks away. */
export function mark(places: readonly Range[], now: number): void {
  if (typeof Highlight === "undefined" || !CSS.highlights) return; // still counted, and gone to
  if (places.length === 0) {
    CSS.highlights.delete(ALL);
    CSS.highlights.delete(NOW);
    return;
  }
  CSS.highlights.set(ALL, new Highlight(...places));
  const one = places[now];
  if (one) CSS.highlights.set(NOW, new Highlight(one));
}
