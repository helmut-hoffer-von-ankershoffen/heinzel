// The sheet and the list: a modal dialog of the browser, so it also stands over another one that is open, and closing
// it leads back into that one as it was.
import { type ReactNode, type RefObject, useLayoutEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";

export function Pane({
  own = false,
  titleId,
  focus,
  onClose,
  className,
  children,
}: Readonly<{
  /** Part of pointing itself: never pointed at, never in a picture. */
  own?: boolean;
  titleId: string;
  /** What has the focus first; without it the pane itself, whose name a screen reader then says. */
  focus?: RefObject<HTMLElement | null>;
  onClose: () => void;
  className: string;
  children: ReactNode;
}>) {
  const dialog = useRef<HTMLDialogElement>(null);
  usePaneFocus({ open: true, pane: dialog, onClose });
  useLayoutEffect(() => {
    const element = dialog.current;
    if (!element) return;
    element.showModal();
    (focus?.current ?? element).focus({ preventScroll: true });
    return () => element.close();
  }, [focus]);
  return createPortal(
    <dialog
      ref={dialog}
      tabIndex={-1}
      data-focus-ring="parent"
      data-point={own ? "sheet" : undefined}
      aria-modal="true"
      aria-labelledby={titleId}
      className="viewport-overlay fixed z-(--layer-modal) m-0 flex max-h-none max-w-none items-center justify-center border-0 bg-transparent text-foreground outline-none backdrop:bg-black/50 max-sm:items-end"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      // Escape while another dialog is open below it: the browser tells the one on top.
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      // The browser closed it by itself; this one says so late, also when it has long been taken away.
      onClose={(event) => {
        if (event.currentTarget.isConnected && !event.currentTarget.open) onClose();
      }}
    >
      <div
        className={cn(
          "flex max-h-full flex-col overflow-hidden rounded-xl border border-border bg-popover shadow-2xl",
          className,
        )}
      >
        {children}
      </div>
    </dialog>,
    document.body,
  );
}
