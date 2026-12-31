/** Observe only the rows still in this chat. WebKit sends a zero-size notification for a detached
 * row even while the list is laying out its replacement. Drop it at the mutation checkpoint instead.
 * The message follower stops at the end marker; the card follower also needs the rows below it. */
export function chatRows(observer: ResizeObserver, list: HTMLElement, end?: HTMLElement) {
  const watched = new Set<Element>();
  return () => {
    let removed = false;
    for (const row of watched) {
      if (row.parentElement === list) continue;
      observer.unobserve(row);
      watched.delete(row);
      removed = true;
    }
    for (const row of list.children) {
      if (row === end) break;
      if (watched.has(row)) continue;
      watched.add(row);
      observer.observe(row);
    }
    return removed;
  };
}
