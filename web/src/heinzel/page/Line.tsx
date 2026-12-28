import { ChevronDown } from "lucide-react";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { toTop } from "@/chat/inside/holdPlace";
import { Button } from "@/components/ui/button";

/** A line that answers its question closed, and is changed open; without `children` there is nothing to open. */
export function Line({
  sign,
  says,
  opened = false,
  children,
}: {
  sign: ReactNode;
  says: string;
  opened?: boolean;
  children?: ReactNode;
}) {
  const id = useId();
  const [open, setOpen] = useState(opened);
  const row = useRef<HTMLLIElement>(null);
  // A link leads here: it is open and in sight.
  useEffect(() => {
    if (!opened) return;
    setOpen(true);
    if (row.current) toTop(row.current);
  }, [opened]);
  if (!children)
    return (
      <li className="flex min-h-12 items-center gap-3 px-3 py-2 [&_svg]:size-4 [&_svg]:shrink-0">
        {sign}
        <span className="min-w-0 flex-1">{says}</span>
      </li>
    );
  return (
    <li ref={row}>
      <h3>
        <Button
          type="button"
          variant="ghost"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen(!open)}
          className="h-auto min-h-12 w-full justify-start gap-3 rounded-none px-3 py-2 text-left font-normal whitespace-normal @lg:text-base"
        >
          {sign}
          <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{says}</span>
          <ChevronDown aria-hidden className={`size-4 text-muted-foreground ${open ? "rotate-180" : ""}`} />
        </Button>
      </h3>
      <div id={id} hidden={!open} className="px-3 pt-1 pb-4">
        {open && children}
      </div>
    </li>
  );
}
