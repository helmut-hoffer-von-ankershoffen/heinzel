// Saving on click (ADR 0186): a plugin view's small private write runs on the person's own click, with a quiet toast
// instead of a dialog. The server says which calls may (`consent: "click"`); the app checks here that a real click or
// key press inside the visible view asked for it. Everything else, and anything in doubt, goes to the dialog.
import { Check, CircleAlert, Loader2, RotateCw, X } from "lucide-react";
import { type KeyboardEvent, type MouseEvent, useCallback, useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import type { SchemaOperationCall } from "@/api/client";
import { stream } from "@/api/stream";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

/** How long after a click or key press inside the view its write still counts as asked for by it. */
export const GESTURE_MS = 1500;
/** How long "Saved" stays; a failure stays until the person retries or closes it. */
export const SAVED_MS = 4000;

type Activation = { userActivation?: { isActive: boolean } };

/**
 * Whether a write may run without the dialog now: a trusted click or key press landed in the view within
 * `GESTURE_MS`, the browser (where it can tell) still counts the page as activated by the person, and the view and the
 * page are visible.
 */
export function genuineClick(at: number | null, visible: boolean, now = performance.now()): boolean {
  if (!visible || document.visibilityState === "hidden") return false;
  if (at === null || now < at || now - at > GESTURE_MS) return false;
  const activation = (navigator as Navigator & Activation).userActivation;
  return activation ? activation.isActive : true;
}

/**
 * The last click or key press the person made inside a view: only trusted events count, so the view's own code can't
 * make one up. `handlers` go on the element around the view.
 */
export function useGesture() {
  const at = useRef<number | null>(null);
  const onClickCapture = useCallback((event: MouseEvent) => {
    if (event.nativeEvent.isTrusted) at.current = performance.now();
  }, []);
  const onKeyDownCapture = useCallback((event: KeyboardEvent) => {
    if (event.nativeEvent.isTrusted && (event.key === "Enter" || event.key === " ")) at.current = performance.now();
  }, []);
  return { handlers: { onClickCapture, onKeyDownCapture }, at };
}

/** Run `call` as the dialog would, through the same stream endpoint, so the head records it the same way. */
export function runOnClick(call: SchemaOperationCall): Promise<unknown> {
  return stream<unknown>(call.path, call.query, () => undefined, undefined, call.body ?? undefined);
}

export type Saving =
  | { stage: "saving"; label: string }
  | { stage: "saved"; label: string }
  | { stage: "failed"; label: string; error: string; retry: () => void };

/** Saving…, Saved, or Not saved with the reason and Retry: small, at the bottom, never a modal. */
export function SaveToast({ saving, onClose }: { saving: Saving | null; onClose: () => void }) {
  const stage = saving?.stage;
  useEffect(() => {
    if (stage !== "saved") return;
    const timer = window.setTimeout(onClose, SAVED_MS);
    return () => window.clearTimeout(timer);
  }, [stage, onClose]);
  if (!saving) return null;
  const failed = saving.stage === "failed";
  const Icon = saving.stage === "saving" ? Loader2 : failed ? CircleAlert : Check;
  return createPortal(
    <div
      data-save-toast={saving.stage}
      className="fixed bottom-[calc(4.75rem+var(--hz-viewport-safe-bottom,0px))] left-1/2 z-(--layer-popover) flex max-w-[calc(var(--hz-viewport-width,100vw)-2rem)] -translate-x-1/2 items-center gap-2 rounded-xl border border-border bg-popover p-1.5 pl-3 text-sm shadow-xl"
    >
      <Icon
        aria-hidden
        className={cn(
          "size-4 shrink-0",
          saving.stage === "saving" && "motion-safe:animate-spin",
          failed ? "text-bad" : saving.stage === "saved" ? "text-ok" : "text-muted-foreground",
        )}
      />
      <span role={failed ? "alert" : "status"} className="min-w-0 break-words">
        {/* The person just clicked it; a screen reader still hears which action it was. */}
        <span className="sr-only">{saving.label}: </span>
        {saving.stage === "saving"
          ? t("save.saving")
          : saving.stage === "saved"
            ? t("save.saved")
            : t("save.failed", { error: saving.error })}
      </span>
      {failed && (
        <PaneActions className="mt-0 border-t-0 p-0">
          <PaneAction key="retry" icon={RotateCw} onClick={saving.retry}>
            {t("op.retry")}
          </PaneAction>
          <PaneAction key="close" icon={X} ghost onClick={onClose}>
            {t("op.close")}
          </PaneAction>
        </PaneActions>
      )}
    </div>,
    document.body,
  );
}
