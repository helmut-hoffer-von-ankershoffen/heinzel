// One block of the panel: the question it answers as its heading, then the answer. While it is read, a quiet line; when
// that fails, one sentence and the press that tries again.
import { ChevronRight, type LucideIcon } from "lucide-react";
import { createContext, type ReactNode, type RefObject, useId } from "react";
import { Button } from "@/components/ui/button";
import { NavRow } from "@/components/ui/nav-row";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import type { Part } from "./parts";

/** The id of the block's heading, for a control that the heading already names. */
export const BlockHeading = createContext("");

export function Block({
  title,
  heading: box,
  part,
  children,
}: Readonly<{
  title: string;
  /** Where a press outside leads to this one: its heading takes the focus, and says which part it is. */
  heading?: RefObject<HTMLHeadingElement | null>;
  part?: Part;
  children: ReactNode;
}>) {
  const heading = useId();
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-2 border-b border-border px-4 py-4 last:border-b-0">
      <h2
        id={heading}
        ref={box}
        {...(part && { "data-part": part, "data-focus-quiet": "", tabIndex: -1 })}
        className="scroll-mt-14 text-ui font-semibold outline-none"
      >
        {title}
      </h2>
      <BlockHeading value={heading}>{children}</BlockHeading>
    </section>
  );
}

type Read = { isPending: boolean; isError: boolean; isFetching: boolean; refetch: () => unknown };

/** Stands in the place of an answer that isn't there. */
export function NotYet({ read, failed }: Readonly<{ read: Read; failed: string }>) {
  if (read.isError)
    return (
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <p role="alert" className="min-w-0 flex-1">
          {failed}
        </p>
        <Button type="button" data-pane-action size="sm" disabled={read.isFetching} onClick={() => void read.refetch()}>
          {t("oneChat.tryAgain")}
        </Button>
      </div>
    );
  return (
    <div role="status" aria-label={t("state.loading")} className="flex flex-col gap-2 py-1">
      <span className="h-3 w-3/4 rounded bg-muted motion-safe:animate-pulse" />
      <span className="h-3 w-1/2 rounded bg-muted motion-safe:animate-pulse" />
    </div>
  );
}

/** A line that opens something: the whole width is the button. */
export function Row({
  icon: Icon,
  title,
  note,
  end,
  expanded,
  onClick,
}: Readonly<{
  icon: LucideIcon;
  title: ReactNode;
  note?: ReactNode;
  end?: ReactNode;
  /** It unfolds below instead of leading elsewhere. */
  expanded?: boolean;
  onClick: () => void;
}>) {
  return (
    <NavRow aria-expanded={expanded} onClick={onClick} className="-mx-2 py-1.5">
      <Icon aria-hidden className="size-4 shrink-0 text-icon" />
      <span className="min-w-0 flex-1">
        <span className="block [overflow-wrap:anywhere]">{title}</span>
        {note && <span className="block text-xs text-muted-foreground [overflow-wrap:anywhere]">{note}</span>}
      </span>
      {end && <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{end}</span>}
      <ChevronRight aria-hidden className={cn("size-4 shrink-0 text-icon", expanded && "rotate-90")} />
    </NavRow>
  );
}
