// A block of Mermaid in any text of the app, drawn. Until the drawing is there, and whenever there can't be
// one, its text stands in its place; so do diagrams a Heinzel is still writing.
import { Code, Maximize2, Workflow, Wrench } from "lucide-react";
import {
  createContext,
  type ReactNode,
  type RefObject,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { PaneAction, PaneChrome } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { draw, isDrawn, keyOf, known } from "./draw";
import { Large } from "./Large";
import { useLook } from "./look";
import { shown } from "./picture";
import type { Drawn, Undrawn } from "./render";

/** What an answer of a Heinzel offers for a diagram that can't be drawn: to ask that Heinzel with these words. */
export const Mend = createContext<((words: string) => void) | null>(null);

/** Drawn for a width in steps: a page that grows by a few points keeps its picture. */
const STEP = 40;
const NARROW = 240;
const WIDE = 1_000;
/** So long the place stays empty in a text that is whole: no text flashes up before its drawing. */
const LATE_MS = 400;

function useRoom() {
  const box = useRef<HTMLElement>(null);
  const [room, setRoom] = useState(0);
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    const measure = () => {
      const inside = element.clientWidth - 24;
      if (inside > 0) setRoom(Math.min(WIDE, Math.max(NARROW, Math.floor(inside / STEP) * STEP)));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [box, room] as const;
}

/** The drawing of `text`; the last one stays while a new one for another width or theme is on its way. */
function useDrawing(text: string | null, width: number): Drawn | Undrawn | null {
  const look = useLook();
  const [, setSeen] = useState(0);
  const last = useRef<{ text: string; done: Drawn | Undrawn } | null>(null);
  const ask = text === null || width === 0 ? null : { text, look, width };
  const key = ask && keyOf(ask);
  const now = key ? known(key) : null;
  // biome-ignore lint/correctness/useExhaustiveDependencies: the key says all of what is asked
  useEffect(() => {
    if (!ask || now) return;
    let here = true;
    void draw(ask).then((done) => {
      if (!here) return;
      last.current = { text: ask.text, done };
      setSeen((seen) => seen + 1);
    });
    return () => {
      here = false;
    };
  }, [key]);
  if (now && text !== null) last.current = { text, done: now };
  return last.current?.text === text ? last.current.done : null;
}

const whyWords = ({ why, line, said }: Undrawn) =>
  why === "wrong" && line && said ? t("diagram.why.line", { line, said }) : t(`diagram.why.${why}`);

function mendWords({ why, line, said }: Undrawn): string {
  const reason =
    why === "much" || why === "slow"
      ? t("diagram.mendWhy.much")
      : why === "kind"
        ? t("diagram.mendWhy.kind")
        : line && said
          ? t("diagram.mendWhy.line", { line, said })
          : "";
  return t("diagram.mendWords", { why: reason }).replace(/ {2,}/g, " ");
}

/** The place grows or shrinks from the text to the drawing instead of jumping, once somebody has seen the text. */
function useGlide(box: RefObject<HTMLElement | null>, drawn: boolean) {
  const before = useRef<{ drawn: boolean; height: number } | null>(null);
  const seen = useRef(false);
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      seen.current = true;
    });
    return () => cancelAnimationFrame(frame);
  }, []);
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    const height = element.offsetHeight;
    const from = before.current;
    before.current = { drawn, height };
    if (
      !seen.current ||
      !from ||
      from.drawn === drawn ||
      from.height === height ||
      typeof element.animate !== "function"
    )
      return;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    element.animate([{ height: `${from.height}px` }, { height: `${height}px` }], { duration: 220, easing: "ease-out" });
  });
}

/** Whether to show the text while the drawing is made: at once if it was being written, else only if it takes long. */
function useLate(open: boolean): boolean {
  const [late, setLate] = useState(open);
  useEffect(() => {
    const timer = window.setTimeout(() => setLate(true), LATE_MS);
    return () => window.clearTimeout(timer);
  }, []);
  return late || open;
}

/**
 * `open`: its last line is not written yet. `children`: how its text looks where it stands.
 */
export function Diagram({ text, open = false, children }: { text: string; open?: boolean; children: ReactNode }) {
  const [box, room] = useRoom();
  const done = useDrawing(open ? null : text, room);
  const late = useLate(open);
  const [asText, setAsText] = useState(false);
  const [large, setLarge] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const about = useId();
  const mend = useContext(Mend);
  const drawn = done && isDrawn(done) ? done : null;
  const wrong = done && !isDrawn(done) ? done : null;
  useGlide(box, Boolean(drawn) && !asText);
  const title = drawn?.title || t("diagram.name");
  return (
    <figure ref={box} aria-label={title} className="my-2 min-w-0 overflow-hidden" data-diagram={drawn ? "drawn" : ""}>
      {drawn && !asText ? (
        <div className="relative rounded-lg border border-border bg-card p-3 pt-11 [print-color-adjust:exact] print:pt-3 print:[&_[data-pane-chrome]]:hidden">
          <Button
            ref={opener}
            type="button"
            variant="ghost"
            data-view-controls=""
            aria-label={t("diagram.enlarge", { title })}
            aria-describedby={about}
            onClick={() => setLarge(true)}
            className="block h-auto w-full cursor-zoom-in p-0 hover:bg-transparent"
          >
            <img
              src={shown(drawn.svg)}
              alt=""
              width={drawn.width}
              height={drawn.height}
              className="mx-auto block h-auto max-h-[calc(var(--hz-viewport-height,100dvh)*0.75)] w-auto max-w-full"
            />
          </Button>
          {/* What a reader hears: the diagram's own words about itself, or all of its text. */}
          <p id={about} className="sr-only">
            {drawn.about || (drawn.title ? "" : text)}
          </p>
          <PaneChrome>
            <PaneAction ghost icon={Code} onClick={() => setAsText(true)}>
              {t("diagram.source")}
            </PaneAction>
            <PaneAction ghost icon={Maximize2} onClick={() => setLarge(true)}>
              {t("diagram.enlarge", { title })}
            </PaneAction>
          </PaneChrome>
        </div>
      ) : (
        <div className={cn("[&>*]:my-0", !done && !late && "invisible")}>{children}</div>
      )}
      {drawn && asText && (
        <Button type="button" variant="ghost" size="sm" data-pane-action onClick={() => setAsText(false)}>
          <Workflow aria-hidden />
          {t("diagram.drawing")}
        </Button>
      )}
      {wrong && (
        <figcaption className="mt-1 flex flex-wrap items-center gap-x-3 text-sm text-muted-foreground">
          <span className="min-w-0 [overflow-wrap:anywhere]">{whyWords(wrong)}</span>
          {mend && wrong.why !== "none" && (
            <Button type="button" variant="ghost" size="sm" data-pane-action onClick={() => mend(mendWords(wrong))}>
              <Wrench aria-hidden />
              {t("diagram.mend")}
            </Button>
          )}
        </figcaption>
      )}
      {large && drawn && (
        <Large drawn={drawn} text={text} title={title} opener={opener} onClose={() => setLarge(false)} />
      )}
    </figure>
  );
}
