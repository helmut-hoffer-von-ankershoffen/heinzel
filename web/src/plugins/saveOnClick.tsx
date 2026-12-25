// Saving on click (ADR 0186): a plugin view's small private write runs on the person's own click, with a quiet toast
// instead of a dialog. The server says which calls may (`consent: "click"`); the app checks here that a real press of a
// control inside the visible view asked for this one write. Everything else, and anything in doubt, goes to the dialog.
import { Check, CircleAlert, Loader2, RotateCw, X } from "lucide-react";
import { type KeyboardEvent, type MouseEvent, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { SchemaOperationCall } from "@/api/client";
import { timedOut } from "@/api/deadline";
import { stream } from "@/api/stream";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { writeRunning } from "@/lib/operationRun";
import { cn } from "@/lib/utils";

/** How long after a click on a control inside the view its write still counts as asked for by it. */
export const GESTURE_MS = 1500;
/** How long "Saved" stays; a failure stays until the person retries or closes it. */
export const SAVED_MS = 4000;

type Activation = { userActivation?: { isActive: boolean } };

/**
 * Whether a write may run without the dialog now: a trusted click on a control landed in the view within
 * `GESTURE_MS`, the browser (where it can tell) still counts the page as activated by the person, and the view and the
 * page are visible. A guard against a view saving by mistake or by habit, not against a hostile view: a view is
 * trusted installed code in the app's own page (ADR 0094) and could call the endpoint itself.
 */
export function genuineClick(at: number | null, visible: boolean, now = performance.now()): boolean {
  if (!visible || document.visibilityState === "hidden") return false;
  if (at === null || now < at || now - at > GESTURE_MS) return false;
  const activation = (navigator as Navigator & Activation).userActivation;
  return activation ? activation.isActive : true;
}

/** One click save at a time across every view, Retry included: set while one runs. */
let clickSaving = false;

/**
 * Take the one click save: false while another view's click save runs or a write is being asked about or running (the
 * dialog's), so a press then goes to the dialog. `releaseClickSave` gives it back when the save settles.
 */
export function holdClickSave(): boolean {
  if (clickSaving || writeRunning()) return false;
  clickSaving = true;
  return true;
}

export function releaseClickSave(): void {
  clickSaving = false;
}

/** Whether a click save may start now (nothing else is saving, asking or running); `holdClickSave` takes it. */
export const clickSaveFree = (): boolean => !clickSaving && !writeRunning();

/** A control a person presses to act: a button, a checkbox, a radio, a switch; never a text field or a link. */
const CONTROL =
  'button, input[type="submit"], input[type="button"], input[type="checkbox"], input[type="radio"], [role="button"], [role="checkbox"], [role="switch"], [role="menuitem"]';
/** Controls whose Enter or Space the browser turns into a click of its own: that click is the press, not the key. */
const NATIVE = 'button, input[type="submit"], input[type="button"], input[type="checkbox"], input[type="radio"]';
/** Where Enter and Space are typing, not pressing. */
const TYPING =
  'input:not([type="submit"]):not([type="button"]):not([type="checkbox"]):not([type="radio"]), textarea, select, [contenteditable]:not([contenteditable="false"])';

/**
 * Whether a trusted event's target is a control the person pressed. A key counts only on a control the browser doesn't
 * click for it (a `role="button"`, not a native button), so Space on key down and the browser's own click are one press.
 */
export function pressedControl(target: EventTarget | null, key?: string): boolean {
  if (!(target instanceof Element)) return false;
  const control = target.closest(CONTROL);
  if (key === undefined) return control !== null;
  if (!["Enter", " "].includes(key) || target.closest(TYPING)) return false;
  return control !== null && !control.matches(NATIVE);
}

type KeyPress = Pick<
  globalThis.KeyboardEvent,
  "key" | "repeat" | "isComposing" | "altKey" | "ctrlKey" | "metaKey" | "shiftKey"
>;

/** Whether `shortcut`, one entry of `aria-keyshortcuts` ("A", "Shift+R"), is the key just pressed. */
function namesKey(shortcut: string, event: KeyPress): boolean {
  const names = shortcut.split("+");
  const key = names.pop() ?? "";
  const held = (name: string) => names.includes(name);
  return (
    key.toLowerCase() === event.key.toLowerCase() &&
    held("Alt") === event.altKey &&
    held("Control") === event.ctrlKey &&
    held("Meta") === event.metaKey &&
    // Some keyboards need Shift to type a sign at all ("?"), so only a letter says whether it was meant.
    (held("Shift") === event.shiftKey || !/^\p{L}$/u.test(key))
  );
}

/** Out of a person's reach: switched off, or not on show. */
const outOfReach = (control: Element) =>
  control.matches(':disabled, [aria-disabled="true"]') ||
  control.closest('[hidden], [inert], [aria-hidden="true"]') !== null ||
  control.checkVisibility?.() === false;

/**
 * The control whose own key (`aria-keyshortcuts`) the person pressed while the focus was in the view. Only one that is
 * on show and switched on, and only if no other names the same key; never while typing or for a key that is held down.
 * Enter and Space stay with the control that has the focus.
 */
export function namedControl(view: Element, target: EventTarget | null, event: KeyPress): Element | null {
  if (event.repeat || event.isComposing || ["Enter", " "].includes(event.key)) return null;
  if (!(target instanceof Element) || target.closest(TYPING)) return null;
  const named = [...view.querySelectorAll("[aria-keyshortcuts]")].filter(
    (control) =>
      control.matches(CONTROL) &&
      !outOfReach(control) &&
      (control.getAttribute("aria-keyshortcuts") ?? "").split(/\s+/).some((shortcut) => namesKey(shortcut, event)),
  );
  return named.length === 1 ? (named[0] ?? null) : null;
}

/** The control a press landed on, for the toast to stand clear of. */
const controlOf = (target: EventTarget | null) => (target instanceof Element ? target.closest(CONTROL) : null);

/** The person's last press in any view: for what the SDK offers all of them, which knows no view it was called from. */
let lastPress: number | null = null;
/** Whether a genuine press in a view asked for this now; true at most once per press. */
export function takePress(): boolean {
  const genuine = genuineClick(lastPress, true);
  lastPress = null;
  return genuine;
}

/**
 * The person's last press of a control inside a view: only trusted events count, so the view's own code can't make one
 * up, and only a press on a control (never typing in a field). `take` uses it up: one press is one write. `control` is
 * what was pressed, for as long as it is on the page. `handlers` go on the element around the view.
 */
export function useGesture() {
  const at = useRef<number | null>(null);
  const control = useRef<Element | null>(null);
  const press = useCallback((target: EventTarget | null) => {
    at.current = performance.now();
    lastPress = at.current;
    control.current = controlOf(target);
  }, []);
  const onClickCapture = useCallback(
    (event: MouseEvent) => {
      if (event.nativeEvent.isTrusted && pressedControl(event.target)) press(event.target);
    },
    [press],
  );
  const onKeyDownCapture = useCallback(
    (event: KeyboardEvent) => {
      if (!event.nativeEvent.isTrusted) return;
      const pressed = pressedControl(event.target, event.key)
        ? event.target
        : namedControl(event.currentTarget, event.target, event.nativeEvent);
      if (pressed) press(pressed);
    },
    [press],
  );
  /** Whether a genuine press asked for a write now; true at most once per press. */
  const take = useCallback((visible: boolean): boolean => {
    const genuine = genuineClick(at.current, visible);
    at.current = null;
    return genuine;
  }, []);
  return { handlers: { onClickCapture, onKeyDownCapture }, at, control, take };
}

/** How long a click save waits for its answer; then the shared one-at-a-time hold is given back (ADR 0186). */
export const CLICK_SAVE_MS = 30_000;
/** Why a click save didn't start: another write holds the turn. Shown in the toast with Retry. */
export const CLICK_SAVE_BUSY = "Another change is being saved, confirmed or running";
/** Why a click save has no outcome: no answer within `CLICK_SAVE_MS`; it may have been saved. */
export const CLICK_SAVE_UNKNOWN = "No answer in time; it may have been saved. Reload to see";

/**
 * Run `call` as the dialog would, through the same stream endpoint, so the head records it the same way. A request
 * that never settles (a half-open connection, sleep and wake) ends at `CLICK_SAVE_MS` with an unknown outcome.
 */
export async function runOnClick(call: SchemaOperationCall): Promise<unknown> {
  try {
    return await stream<unknown>(
      call.path,
      call.query,
      () => undefined,
      AbortSignal.timeout(CLICK_SAVE_MS),
      call.body ?? undefined,
    );
  } catch (error) {
    if (timedOut(error)) throw new Error(CLICK_SAVE_UNKNOWN);
    throw error;
  }
}

/** What an action calls its save, where "Saving", "Saved" and "Not saved" are the wrong words for it. */
export type SaveWords = { saving?: string | null; saved?: string | null; notSaved?: string | null };
/** `words` are the action's own; `by` is the control that was pressed. */
export type Saving = { label: string; words?: SaveWords; by?: Element | null } & (
  | { stage: "saving" }
  | { stage: "saved" }
  | { stage: "failed"; error: string; retry: () => void }
);

/** The room kept between the toast and the control that was pressed, and to the window's edges. */
const CLEAR = 8;
type Box = Pick<DOMRect, "left" | "top" | "right" | "bottom">;

/**
 * Where the toast has to stand so that it does not cover the pressed control: null for its own place, else its top.
 * Above the control if there is room under `top`, the lower edge of the app's bar, else below it if there is room above
 * `end`, the window's lower edge or a phone's bar.
 */
export function clearOf(toast: Box, control: Box, top: number, end: number): number | null {
  const covers =
    toast.left < control.right + CLEAR &&
    toast.right > control.left - CLEAR &&
    toast.top < control.bottom + CLEAR &&
    toast.bottom > control.top - CLEAR;
  if (!covers) return null;
  const tall = toast.bottom - toast.top;
  const above = control.top - CLEAR - tall;
  if (above >= top + CLEAR) return above;
  const below = control.bottom + CLEAR;
  return below + tall <= end - CLEAR ? below : null;
}

/** The toast's `top` while its own place would cover `control`; measured again when anything scrolls or changes size. */
function useClearOf(toast: React.RefObject<HTMLElement | null>, control: Element | null | undefined, what: unknown) {
  const [top, setTop] = useState<number | null>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `what` the toast says changes its size
  useLayoutEffect(() => {
    if (!control) return setTop(null);
    const place = () => {
      const element = toast.current;
      if (!element || !control.isConnected) return setTop(null);
      // Its own place, not where an earlier measurement put it.
      const { left, right, height } = element.getBoundingClientRect();
      const { top: set, bottom } = element.style;
      element.style.top = "";
      element.style.bottom = "";
      const { top: home } = element.getBoundingClientRect();
      element.style.top = set;
      element.style.bottom = bottom;
      const bar = document.querySelector(".workspace-topbar")?.getBoundingClientRect().bottom ?? 0;
      const end = document.querySelector("[data-phone-navigation]")?.getBoundingClientRect().top ?? innerHeight;
      setTop(clearOf({ left, right, top: home, bottom: home + height }, control.getBoundingClientRect(), bar, end));
    };
    place();
    // Its Retry and Close take their final size only after this: a toast that grows must not grow over the control.
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(place);
    if (toast.current) observer?.observe(toast.current);
    observer?.observe(control);
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      observer?.disconnect();
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [toast, control, what]);
  return top;
}

/**
 * Saving…, Saved, or Not saved with the reason and Retry: small, at the bottom, never a modal. It is never in the way:
 * until it offers a Retry, a press on it goes to the page below, and it stands clear of the control just pressed.
 */
export function SaveToast({ saving, onClose }: { saving: Saving | null; onClose: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const top = useClearOf(box, saving?.by, saving);
  useEffect(() => {
    if (saving?.stage !== "saved") return;
    const timer = window.setTimeout(onClose, SAVED_MS);
    return () => window.clearTimeout(timer);
  }, [saving, onClose]);
  if (!saving) return null;
  const failed = saving.stage === "failed";
  const Icon = saving.stage === "saving" ? Loader2 : failed ? CircleAlert : Check;
  return createPortal(
    <div
      ref={box}
      data-save-toast={saving.stage}
      style={top === null ? undefined : { top, bottom: "auto" }}
      className={cn(
        "fixed bottom-[calc(4.75rem+var(--hz-viewport-safe-bottom,0px))] left-1/2 z-(--layer-popover) flex w-max max-w-[calc(var(--hz-viewport-width,100vw)-2rem)] -translate-x-1/2 items-center gap-2 rounded-xl border border-border bg-popover p-1.5 pl-3 text-sm shadow-xl",
        !failed && "pointer-events-none",
      )}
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
          ? saving.words?.saving
            ? `${saving.words.saving}…`
            : t("save.saving")
          : saving.stage === "saved"
            ? (saving.words?.saved ?? t("save.saved"))
            : t("save.failed", { word: saving.words?.notSaved ?? t("save.notSaved"), error: saving.error })}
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
