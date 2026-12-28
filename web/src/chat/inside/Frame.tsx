// Where something about this chat opens: a column beside it, a window above the message field, or on a phone a sheet
// from below. What covers the chat closes on Escape, on a press beside it and by a finger that takes it away; the button
// that opened it stays in sight and closes it too, and so does the panel's own cross.
import {
  type ReactNode,
  type RefObject,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { ReadingSlot } from "@/chat/reading/slot";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";
import { ChatPlaceContext } from "./place";
import { pullShut } from "./pullShut";

export type Form = "column" | "above" | "sheet";
/** Below this width of the window, what opens comes from below over the whole width. */
export const SHEET = 640;
/** What stays between a window and the field below it, and the chat's edge. */
const GAP = 8;

/** Where the chat's head ends and its field begins, whose heights differ: what opens stands between them. */
function useBetween(pane: RefObject<HTMLElement | null>, form: Form) {
  const [between, setBetween] = useState({ head: 0, foot: 0, right: 0 });
  useLayoutEffect(() => {
    const chat = pane.current?.parentElement;
    if (!chat || form === "column") return;
    const measure = () => {
      const head = chat.querySelector<HTMLElement>(":scope > .chat-panel-header")?.offsetHeight ?? 0;
      const field = chat.querySelector<HTMLElement>(":scope > [data-chat-foot]");
      const box = chat.getBoundingClientRect();
      const foot = field ? box.bottom - field.getBoundingClientRect().top : 0;
      const right = Number.parseFloat(getComputedStyle(chat).paddingRight) || 0;
      setBetween((was) =>
        was.head === head && was.foot === foot && was.right === right ? was : { head, foot, right },
      );
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    for (const part of [chat, ...chat.children]) observer.observe(part);
    return () => observer.disconnect();
  }, [pane, form]);
  return between;
}

type Props = {
  form: Form;
  label: string;
  opener: RefObject<HTMLElement | null>;
  onClose: () => void;
  /** As a sheet it is no higher than what stands in it. */
  fits?: boolean;
  /** Above the message field it has room for a text to be read. */
  roomy?: boolean;
  children: ReactNode;
};

export function Frame({ form, label, opener, onClose, fits = false, roomy = false, children }: Readonly<Props>) {
  const pane = useRef<HTMLElement>(null);
  const under = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<HTMLElement | null>(null);
  const slot = useMemo(() => ({ place, under }), [place]);
  const [within, setWithin] = useState(false);
  // Beside the chat it covers nothing and stays: there Escape is its own only while the keyboard is in it.
  usePaneFocus({
    open: form !== "column" || within,
    pane,
    opener,
    onClose,
    into: form === "column" ? "none" : "pane",
  });
  useEffect(() => {
    const sheet = pane.current;
    if (!sheet || form !== "sheet") return;
    return pullShut(sheet, "down", onClose);
  }, [form, onClose]);
  const { head, foot, right } = useBetween(pane, form);
  // What stands in it may be put there from elsewhere, so the focus is heard where it is, not through React.
  useEffect(() => {
    const box = pane.current;
    if (!box) return;
    const enters = () => setWithin(true);
    const leaves = (event: FocusEvent) => setWithin(box.contains(event.relatedTarget as Node | null));
    box.addEventListener("focusin", enters);
    box.addEventListener("focusout", leaves);
    return () => {
      box.removeEventListener("focusin", enters);
      box.removeEventListener("focusout", leaves);
    };
  }, []);
  const { width } = useContext(ChatPlaceContext);
  const stands = {
    column: { width },
    above: {
      right: right + GAP,
      bottom: foot + GAP,
      width: `min(${roomy ? 36 : 24}rem, calc(100% - ${right + 2 * GAP}px))`,
      ...(roomy ? { minHeight: `min(30rem, calc(100% - ${head + foot + 2 * GAP}px))` } : {}),
      maxHeight: `calc(100% - ${head + foot + 2 * GAP}px)`,
    },
    sheet: fits ? { maxHeight: `calc(100% - ${head}px - 2.5rem)` } : { top: `calc(${head}px + 2.5rem)` },
  }[form];
  return (
    <>
      {form !== "column" && (
        <div
          aria-hidden
          data-inside-backdrop=""
          style={{ top: form === "above" ? 0 : head }}
          className={cn("inside-backdrop absolute inset-x-0 bottom-0 z-20", form !== "above" && "bg-black/35")}
          onClick={onClose}
        />
      )}
      <aside
        ref={pane}
        aria-label={label}
        data-form={form}
        style={stands}
        className={cn(
          "inside-panel absolute z-20 flex flex-col bg-background outline-none",
          form === "column" && "inset-y-0 right-0 border-l border-border",
          form === "above" && "overflow-hidden rounded-2xl border border-border shadow-xl",
          form === "sheet" && "inset-x-0 bottom-0 rounded-t-2xl border border-border shadow-xl",
        )}
      >
        {form === "sheet" && (
          <Button
            type="button"
            variant="ghost"
            aria-label={t("inside.close")}
            onClick={onClose}
            className="-mb-3 h-11 w-full shrink-0 items-start rounded-t-2xl pt-3 hover:bg-transparent"
          >
            <span aria-hidden className="h-1 w-10 rounded-full bg-icon" />
          </Button>
        )}
        <div ref={under} className="contents">
          <ReadingSlot.Provider value={slot}>{children}</ReadingSlot.Provider>
        </div>
        {/* What is read takes the place of all but the grip of a sheet. */}
        <div
          ref={setPlace}
          className={cn(
            "absolute inset-x-0 bottom-0 z-10 overflow-hidden bg-background empty:hidden",
            form === "sheet" ? "top-8" : "top-0",
          )}
        />
      </aside>
    </>
  );
}
