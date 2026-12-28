// A row that goes somewhere or opens what stands below it, and its small sister: a line of words with a chevron.
import { ChevronRight } from "lucide-react";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

export function NavRow({ className, ...props }: ComponentProps<"button">) {
  return (
    <button
      type="button"
      data-nav-row=""
      className={cn("flex min-h-11 items-center gap-3 rounded-lg px-2 text-left text-sm hover:bg-accent", className)}
      {...props}
    />
  );
}

/** "12 tools ›": opens more about the thing it stands under. */
export function MoreLine({ open, className, children, ...props }: ComponentProps<"button"> & { open: boolean }) {
  return (
    <button
      type="button"
      data-nav-row=""
      aria-expanded={open}
      className={cn(
        "-ml-1 inline-flex min-h-6 items-center gap-0.5 rounded px-1 text-xs text-muted-foreground hover:bg-accent pointer-coarse:min-h-11",
        className,
      )}
      {...props}
    >
      {children}
      <ChevronRight aria-hidden className={cn("size-3.5", open && "rotate-90")} />
    </button>
  );
}
