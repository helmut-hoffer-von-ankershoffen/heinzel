// A modal over the app, as AboutDialog: the page behind it is inert, Escape, the X and a press beside it close it, and
// the focus goes back to what opened it.
import { X } from "lucide-react";
import { type ReactNode, type RefObject, useId, useLayoutEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { PaneAction } from "@/components/PaneActions";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

export function Sheet({
  title,
  line,
  opener,
  wide = false,
  onClose,
  children,
}: {
  title: string;
  line?: string;
  opener: RefObject<HTMLElement | null>;
  wide?: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const titleId = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal();
    return () => {
      if (element?.open) element.close();
      opener.current?.focus({ preventScroll: true });
    };
  }, [opener]);
  return createPortal(
    <dialog
      ref={dialog}
      aria-modal="true"
      aria-labelledby={titleId}
      className="viewport-overlay fixed z-(--layer-modal) m-0 flex max-h-none max-w-none items-center justify-center border-0 bg-transparent p-3 text-foreground backdrop:bg-black/60 sm:p-6"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <div
        className={cn(
          "flex max-h-full min-w-0 flex-col gap-2 overflow-hidden rounded-xl border border-border bg-popover p-3 text-sm shadow-2xl",
          wide ? "w-fit min-w-[min(22rem,100%)] max-w-[min(64rem,100%)]" : "w-[min(26rem,100%)]",
        )}
      >
        <header className="flex shrink-0 items-center gap-2">
          <div className="min-w-0 flex-1 pl-1">
            <h2 id={titleId} className="truncate text-ui font-medium">
              {title}
            </h2>
            {line && <p className="truncate text-xs text-muted-foreground">{line}</p>}
          </div>
          <PaneAction ghost icon={X} onClick={onClose}>
            {t("add.view.close")}
          </PaneAction>
        </header>
        {children}
      </div>
    </dialog>,
    document.body,
  );
}
