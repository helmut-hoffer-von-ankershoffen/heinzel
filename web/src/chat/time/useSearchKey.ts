// Cmd+F, or Ctrl+F, while somebody is in the chat is hz's search: the browser's own finds only what is loaded (ADR
// 0234). Pressed once more in the search field it is the browser's again.
import { type RefObject, useEffect } from "react";

export function useSearchKey(
  list: RefObject<HTMLElement | null>,
  onSearch: ((from: Element | null) => void) | null,
): void {
  useEffect(() => {
    if (!onSearch) return;
    let inChat = false;
    const chat = () => list.current?.closest<HTMLElement>('[role="tabpanel"], aside, [role="complementary"]') ?? null;
    const pressed = (event: PointerEvent) => {
      inChat = event.target instanceof Node && Boolean(chat()?.contains(event.target));
    };
    const key = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== "f" || !(event.metaKey || event.ctrlKey) || event.shiftKey || event.altKey)
        return;
      const here = document.activeElement;
      if (event.defaultPrevented || here?.closest('[role="search"]')) return;
      // Nothing has the focus after a press on plain text: then the press says where somebody is.
      if (!(here && here !== document.body ? chat()?.contains(here) : inChat)) return;
      event.preventDefault();
      onSearch(here);
    };
    document.addEventListener("pointerdown", pressed, true);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("pointerdown", pressed, true);
      document.removeEventListener("keydown", key);
    };
  }, [list, onSearch]);
}
