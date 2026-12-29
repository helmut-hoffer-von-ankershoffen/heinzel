// What the three lists of "Done" share: the search, the end of a list, and a text that was kept.
import { type ReactNode, type Ref, useId } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { NotYet } from "../Block";

/** A text as it was, in a box of its own that scrolls. */
export function Kept({
  title,
  children,
  mono = true,
  box,
  onScroll,
}: Readonly<{ title: string; children: string; mono?: boolean; box?: Ref<HTMLElement>; onScroll?: () => void }>) {
  const heading = useId();
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <p id={heading} className="text-xs font-medium text-muted-foreground">
        {title}
      </p>
      <section
        ref={box}
        onScroll={onScroll}
        aria-labelledby={heading}
        // biome-ignore lint/a11y/noNoninteractiveTabindex: a box that scrolls is reached by the keyboard
        tabIndex={0}
        className={cn(
          "max-h-80 overflow-auto rounded-md bg-muted px-3 py-2 text-xs whitespace-pre-wrap [overflow-wrap:anywhere]",
          mono && "font-mono",
        )}
      >
        {children}
      </section>
    </div>
  );
}

export function Quiet({ children }: Readonly<{ children: ReactNode }>) {
  return <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{children}</p>;
}

/** What stands under a row that was opened, a little to the right of it. */
export function Under({ children }: Readonly<{ children: ReactNode }>) {
  return <div className="flex min-w-0 flex-col gap-3 pt-1 pb-3 pl-7">{children}</div>;
}

type Read = {
  isPending: boolean;
  isError: boolean;
  isFetching: boolean;
  isFetchingNextPage: boolean;
  isFetchNextPageError: boolean;
  hasNextPage: boolean;
  refetch: () => unknown;
  fetchNextPage: () => unknown;
};

/** The way to what is older. */
export function Older({ read, label }: Readonly<{ read: Read; label?: string }>) {
  if (read.isFetchNextPageError)
    return (
      <NotYet
        read={{ ...read, isPending: false, isError: true, refetch: read.fetchNextPage }}
        failed={t("done.unread")}
      />
    );
  if (!read.hasNextPage) return null;
  return (
    <Button
      type="button"
      data-pane-action
      size="sm"
      className="self-start"
      disabled={read.isFetchingNextPage}
      onClick={() => void read.fetchNextPage()}
    >
      {label ?? t("done.older")}
    </Button>
  );
}
