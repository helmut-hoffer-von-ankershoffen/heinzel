import { Loader2 } from "lucide-react";
import { createPortal } from "react-dom";
import { t } from "@/i18n";
import { shownOnTop } from "./onTop";

/** Where the picker's bar will be, while it still loads: a press that shows nothing is pressed again. */
export function Starting() {
  return createPortal(
    <p
      ref={shownOnTop}
      role="status"
      data-point="starting"
      className="fixed inset-auto bottom-[calc(3.75rem+var(--hz-viewport-safe-bottom,0px))] left-1/2 z-(--layer-point) m-0 flex w-max -translate-x-1/2 items-center gap-2 rounded-xl border border-border bg-popover px-3 py-2.5 text-sm text-foreground shadow-xl"
    >
      <Loader2 aria-hidden className="size-4 motion-safe:animate-spin" />
      {t("point.starting")}
    </p>,
    document.body,
  );
}
