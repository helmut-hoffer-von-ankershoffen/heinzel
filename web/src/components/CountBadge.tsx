// The small number on an icon or a row: how many things wait there. Never above 99+, so it stays small; what it counts
// is said in the control's own name, since the number alone means nothing to a screen reader.
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

export const shownCount = (count: number) => (count > 99 ? "99+" : String(count));

/** "Harbor, 3 to read"; the plain name when nothing waits. */
export const namedCount = (name: string, count: number, label: string) =>
  count > 0 ? t(count > 99 ? "nav.waitingMany" : "nav.waiting", { name, count: Math.min(count, 99), label }) : name;

export function CountBadge({ count, className }: { count: number; className?: string }) {
  if (count <= 0) return null;
  return (
    <span
      aria-hidden
      data-count=""
      className={cn(
        "flex h-4 min-w-4 shrink-0 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-medium text-primary-foreground tabular-nums",
        className,
      )}
    >
      {shownCount(count)}
    </span>
  );
}
