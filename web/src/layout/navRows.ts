// The sidebar navigation's rows, one source for its sections, plugin entries and bookmarks: the theme's row height
// (`--row`), the same gap, and a 44px touch target on touch and phone-sized windows (`nav-row` in index.css).
import { cn } from "@/lib/utils";

/** A row of the open navigation: a link or a button the full width. */
export const navLink = ({ isActive }: { isActive: boolean }) =>
  cn(
    "nav-row flex items-center gap-3 truncate rounded-lg px-2.5 h-(--row) text-ui text-foreground/90 transition-colors hover:bg-accent/70 hover:text-foreground [&_svg]:size-(--icon) [&_svg]:shrink-0 [&_svg]:stroke-[1.75] [&_svg]:text-icon",
    isActive && "bg-accent text-accent-foreground [&_svg]:text-accent-foreground",
  );

/** An icon of the collapsed rail. */
export const railLink = ({ isActive }: { isActive: boolean }) =>
  cn(
    "nav-row flex size-9 shrink-0 items-center justify-center rounded-lg text-icon transition-colors hover:bg-accent/70 [&_svg]:size-(--icon) [&_svg]:stroke-[1.75]",
    isActive && "bg-accent text-accent-foreground",
  );

/** The list of the open navigation's rows. */
export const NAV_LIST = "flex flex-col gap-0.5";
/** The rail's column of icons. */
export const RAIL_LIST = "flex flex-col items-center gap-1";
