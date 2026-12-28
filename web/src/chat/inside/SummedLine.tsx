// The thin line in a chat where the part ends that was summed up. The messages above it stay as they are; the line opens
// what the Heinzel still knows of them. It moves down when more is summed up.
import { ChevronDown } from "lucide-react";
import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { Summary } from "./Summary";

type Message = { id: string; role: string; seq: number };

/** Before which of `messages` the line stands; -1 while the place is not on this page. `to`: the last one summed up. */
export function summedAt(messages: readonly Message[], to: number | undefined, left: ReadonlySet<string>): number {
  if (!to || !messages.some(({ seq }) => seq <= to)) return -1;
  // An answer can stand behind the next question, so the line goes by what the person said.
  return messages.findIndex(({ id, role, seq }) => role === "user" && seq > to && !left.has(id));
}

export function SummedLine({ sessionId, name, at }: Readonly<{ sessionId: string; name: string; at: string | null }>) {
  const [open, setOpen] = useState(false);
  const words = useId();
  return (
    <div data-summed-up="" className="flex flex-col gap-2">
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        <span aria-hidden className="h-px flex-1 bg-border" />
        <Button
          type="button"
          variant="ghost"
          aria-expanded={open}
          aria-controls={words}
          onClick={() => setOpen((was) => !was)}
          className="h-auto min-h-6 gap-1 rounded px-1 font-normal text-xs hover:text-foreground pointer-coarse:min-h-11"
        >
          {t("room.line")}
          <ChevronDown aria-hidden className={cn("size-3.5", open && "rotate-180")} />
        </Button>
        <span aria-hidden className="h-px flex-1 bg-border" />
      </div>
      <div id={words}>{open && <Summary sessionId={sessionId} name={name} at={at} />}</div>
    </div>
  );
}
