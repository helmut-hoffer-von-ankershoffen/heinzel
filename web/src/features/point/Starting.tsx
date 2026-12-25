import { Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { t } from "@/i18n";
import { shownOnTop } from "./onTop";

/** Until a screen reader knows the empty status line, in milliseconds: it speaks only what changes there later. */
const KNOWN = 100;

/** Where the picker's bar will be, while it still loads: a press that shows nothing is pressed again. */
export function Starting() {
  const [known, setKnown] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setKnown(true), KNOWN);
    return () => clearTimeout(timer);
  }, []);
  return createPortal(
    <div
      ref={shownOnTop}
      data-point="starting"
      className="fixed inset-auto bottom-[calc(3.75rem+var(--hz-viewport-safe-bottom,0px))] left-1/2 z-(--layer-point) m-0 flex w-max -translate-x-1/2 items-center gap-2 rounded-xl border border-border bg-popover px-3 py-2.5 text-sm text-foreground shadow-xl"
    >
      <Loader2 aria-hidden className="size-4 motion-safe:animate-spin" />
      <span aria-hidden>{t("point.starting")}</span>
      <span role="status" className="sr-only">
        {known && t("point.starting")}
      </span>
    </div>,
    document.body,
  );
}
