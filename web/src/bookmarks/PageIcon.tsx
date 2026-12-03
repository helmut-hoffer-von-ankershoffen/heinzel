// The icon beside the browser's address: the one the page showed, else the one hz keeps for its bookmarked origin.
import { Favicon } from "./Favicon";
import { useBookmarks } from "./queries";
import { originOf } from "./tree";

export function PageIcon({ url, favicon }: Readonly<{ url: string; favicon?: string | null }>) {
  const bookmarks = useBookmarks();
  const origin = originOf(url);
  return <Favicon image={favicon ?? (origin ? bookmarks.data?.favicons?.[origin] : null)} />;
}
