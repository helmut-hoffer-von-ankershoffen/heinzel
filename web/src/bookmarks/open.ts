// Opening a bookmark: the one openLink (syexk), a tab of the built-in browser in the desktop app or the Swift shell;
// elsewhere a new browser tab.
import { openLink } from "@/lib/openLink";

export { opensInApp } from "@/lib/openLink";

/** Open a bookmark where this app browses: the built-in browser in the desktop app, else a new browser tab. */
export function openBookmark(url: string | null | undefined): void {
  if (url) void openLink(url);
}
