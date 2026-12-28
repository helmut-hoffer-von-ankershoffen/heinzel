// A diagram over the whole window: moved by a finger or the mouse, zoomed by two fingers, the wheel, the keys or the
// buttons, copied as text and saved as a picture.
import { Check, Copy, FileCode2, Image as ImageIcon, Scan, X, ZoomIn, ZoomOut } from "lucide-react";
import {
  type KeyboardEvent,
  type MouseEvent,
  type PointerEvent,
  type RefObject,
  useCallback,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { PaneAction, PaneActions, PaneChrome } from "@/components/PaneActions";
import { t } from "@/i18n";
import { keepFile } from "@/lib/keepFile";
import { useLook } from "./look";
import { grounded, nameOf, png, shown } from "./picture";
import type { Drawn } from "./render";
import { type At, fitted, moved, type Size, zoomed } from "./zoom";

const STEP = 1.5;
const KEY_STEP = 60;
/** Safari's own events for two fingers on a trackpad, which other browsers send as a wheel with ctrl. */
type Pinch = Event & { scale: number; clientX: number; clientY: number };

function useView(area: RefObject<HTMLDivElement | null>, picture: Size) {
  const [at, setAt] = useState<At | null>(null);
  const room = useRef<Size>({ width: 0, height: 0 });
  const whole = useCallback(() => setAt(fitted(picture, room.current)), [picture]);
  const zoom = useCallback(
    (by: number, x = room.current.width / 2, y = room.current.height / 2) =>
      setAt((before) => before && zoomed(before, by, { x, y }, picture, room.current)),
    [picture],
  );
  const move = useCallback(
    (x: number, y: number) => setAt((before) => before && moved(before, { x, y }, picture, room.current)),
    [picture],
  );
  useLayoutEffect(() => {
    const element = area.current;
    if (!element) return;
    const measure = () => {
      room.current = { width: element.clientWidth, height: element.clientHeight };
      setAt(fitted(picture, room.current));
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(element);
    return () => observer?.disconnect();
  }, [area, picture]);
  return { at, whole, zoom, move };
}

/** Two fingers, one finger, the mouse and the wheel. React hears a wheel too late to keep the page from zooming. */
function useHands(area: RefObject<HTMLDivElement | null>, { zoom, move }: ReturnType<typeof useView>) {
  const fingers = useRef(new Map<number, { x: number; y: number }>());
  useLayoutEffect(() => {
    const element = area.current;
    if (!element) return;
    const place = ({ clientX, clientY }: { clientX: number; clientY: number }) => {
      const box = element.getBoundingClientRect();
      return [clientX - box.left, clientY - box.top] as const;
    };
    const wheel = (event: WheelEvent) => {
      event.preventDefault();
      if (event.ctrlKey || event.metaKey) zoom(Math.exp(-event.deltaY / 200), ...place(event));
      else move(-event.deltaX, -event.deltaY);
    };
    let scale = 1;
    const pinch = (event: Event) => {
      event.preventDefault();
      const { type, scale: now, clientX, clientY } = event as Pinch;
      if (fingers.current.size === 0 && type === "gesturechange") zoom(now / scale, ...place({ clientX, clientY }));
      scale = type === "gesturestart" ? 1 : now;
    };
    element.addEventListener("wheel", wheel, { passive: false });
    element.addEventListener("gesturestart", pinch);
    element.addEventListener("gesturechange", pinch);
    return () => {
      element.removeEventListener("wheel", wheel);
      element.removeEventListener("gesturestart", pinch);
      element.removeEventListener("gesturechange", pinch);
    };
  }, [area, zoom, move]);
  const spot = (event: PointerEvent) => ({ x: event.clientX, y: event.clientY });
  return {
    onPointerDown: (event: PointerEvent<HTMLDivElement>) => {
      if (event.button !== 0) return;
      event.currentTarget.setPointerCapture?.(event.pointerId);
      fingers.current.set(event.pointerId, spot(event));
    },
    onPointerMove: (event: PointerEvent<HTMLDivElement>) => {
      const before = fingers.current.get(event.pointerId);
      if (!before) return;
      const now = spot(event);
      fingers.current.set(event.pointerId, now);
      const other = [...fingers.current].find(([id]) => id !== event.pointerId)?.[1];
      if (!other) return move(now.x - before.x, now.y - before.y);
      const apart = (one: { x: number; y: number }) => Math.hypot(one.x - other.x, one.y - other.y) || 1;
      const box = event.currentTarget.getBoundingClientRect();
      zoom(apart(now) / apart(before), (now.x + other.x) / 2 - box.left, (now.y + other.y) / 2 - box.top);
      move((now.x - before.x) / 2, (now.y - before.y) / 2);
    },
    onPointerUp: (event: PointerEvent) => fingers.current.delete(event.pointerId),
    onPointerCancel: (event: PointerEvent) => fingers.current.delete(event.pointerId),
    onDoubleClick: (event: MouseEvent<HTMLDivElement>) => {
      const box = event.currentTarget.getBoundingClientRect();
      zoom(2, event.clientX - box.left, event.clientY - box.top);
    },
  };
}

export function Large({
  drawn,
  text,
  title,
  opener,
  onClose,
}: {
  drawn: Drawn;
  text: string;
  title: string;
  opener: RefObject<HTMLButtonElement | null>;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const area = useRef<HTMLDivElement>(null);
  const heading = useId();
  const { ground } = useLook();
  // Up to a million characters: made once, not with every movement.
  const picture = useMemo(() => shown(drawn.svg), [drawn.svg]);
  const view = useView(area, drawn);
  const hands = useHands(area, view);
  const { at, whole, zoom, move } = view;
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  useLayoutEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal();
    area.current?.focus({ preventScroll: true });
    return () => {
      if (element?.open) element.close();
      opener.current?.focus({ preventScroll: true });
    };
  }, [opener]);
  const tried = async (what: () => Promise<void>) => {
    setFailed(false);
    try {
      await what();
    } catch {
      setFailed(true);
    }
  };
  const save = (ending: "svg" | "png") =>
    tried(async () => {
      const name = nameOf(drawn.title, ending);
      const file =
        ending === "png"
          ? new File([await png(drawn, ground)], name, { type: "image/png" })
          : new File([grounded(drawn, ground)], name, { type: "image/svg+xml" });
      await keepFile(file);
    });
  const copy = () =>
    tried(async () => {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    });
  const keys: Record<string, () => void> = {
    "+": () => zoom(STEP),
    "=": () => zoom(STEP),
    "-": () => zoom(1 / STEP),
    "0": whole,
    ArrowLeft: () => move(KEY_STEP, 0),
    ArrowRight: () => move(-KEY_STEP, 0),
    ArrowUp: () => move(0, KEY_STEP),
    ArrowDown: () => move(0, -KEY_STEP),
  };
  const onKeyDown = (event: KeyboardEvent) => {
    const does = event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey ? undefined : keys[event.key];
    if (!does) return;
    event.preventDefault();
    does();
  };
  return createPortal(
    <dialog
      ref={dialog}
      aria-modal="true"
      aria-labelledby={heading}
      className="viewport-overlay fixed z-(--layer-modal) m-0 flex max-h-none max-w-none border-0 bg-transparent p-2 text-foreground backdrop:bg-black/60 sm:p-6"
      onCancel={(event) => {
        event.preventDefault();
        event.stopPropagation(); // React hands it on to the window this diagram stands in, which would close as well.
        onClose();
      }}
      onKeyDown={onKeyDown}
    >
      <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden rounded-xl border border-border bg-card p-2 shadow-2xl">
        <h2 id={heading} className="h-9 shrink-0 truncate pr-14 pl-2 text-ui leading-9 font-medium">
          {title}
        </h2>
        <PaneChrome>
          <PaneAction ghost icon={X} onClick={onClose}>
            {t("op.close")}
          </PaneAction>
        </PaneChrome>
        {/* biome-ignore lint/a11y/useSemanticElements: no element is a place to look around in with the keys */}
        <div
          ref={area}
          role="group"
          // biome-ignore lint/a11y/noNoninteractiveTabindex: the keys move and zoom what is in it
          tabIndex={0}
          aria-label={t("diagram.area", { title })}
          {...hands}
          className="relative min-h-0 flex-1 cursor-grab touch-none overflow-hidden rounded-lg select-none active:cursor-grabbing"
        >
          {at && (
            <img
              src={picture}
              alt={drawn.about || title}
              draggable={false}
              style={{
                width: drawn.width * at.scale,
                height: drawn.height * at.scale,
                transform: `translate(${at.x}px, ${at.y}px)`,
              }}
              className="absolute top-0 left-0 max-w-none"
            />
          )}
        </div>
        {failed && (
          <p role="alert" className="shrink-0 px-2 pt-1 text-sm">
            {t("diagram.notSaved")}
          </p>
        )}
        <PaneActions words="fit" className="shrink-0">
          <PaneAction icon={ZoomOut} onClick={() => zoom(1 / STEP)}>
            {t("diagram.farther")}
          </PaneAction>
          <PaneAction icon={ZoomIn} onClick={() => zoom(STEP)}>
            {t("diagram.closer")}
          </PaneAction>
          <PaneAction icon={Scan} onClick={whole}>
            {t("diagram.whole")}
          </PaneAction>
          <PaneAction icon={copied ? Check : Copy} onClick={() => void copy()}>
            {copied ? t("copy.done") : t("diagram.copy")}
          </PaneAction>
          <PaneAction icon={FileCode2} onClick={() => void save("svg")}>
            {t("diagram.svg")}
          </PaneAction>
          <PaneAction icon={ImageIcon} onClick={() => void save("png")}>
            {t("diagram.png")}
          </PaneAction>
        </PaneActions>
      </div>
    </dialog>,
    document.body,
  );
}
