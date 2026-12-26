// The Heinzelmännchen itself, at what it really does while one waits: it thinks, reads, searches, writes, works, waits
// or has helpers out. Decoration beside the words that say the same. Every moving thing is an element of its own and
// moves by `transform` and `opacity` alone (index.css, `.hz-at-work`), so the page draws nothing anew for it.
import { memo, useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { useAvatarTheme } from "./AvatarTheme";
import { HeinzelAvatar, Parts } from "./HeinzelAvatar";
import { type HeinzelLook, heinzelShapes, parseAccessories, type Shape, viewBox } from "./heinzel";
import { PROPS, type Prop } from "./heinzelProps";

/** `goes`: the message is on its way. The others are hz's own words for a step (`_turn_doing.py`). */
export const PICTURES = ["goes", "think", "read", "search", "write", "work", "wait", "helpers"] as const;
export type Picture = (typeof PICTURES)[number];

/** After so long it moves only now and then: a long piece of work is nothing to watch. */
export const LIVELY_MS = 60_000;
/** On long work: how long it moves, and how long it rests before it moves again. */
export const MOVES_MS = 3_200;
export const RESTS_MS = 9_000;

/** What it has in its hands, the lowest first; each its own element. */
const HOLDS: Record<Picture, readonly Prop[]> = {
  goes: ["letter"],
  think: [],
  read: ["book"],
  search: ["glass"],
  write: ["sheet", "above", "written", "pencil"],
  work: ["hammer"],
  wait: ["hourglass"],
  helpers: [],
};
const HELPERS: readonly HeinzelLook[] = [
  { age: "young", hat: "teal", shirt: "ochre" },
  { age: "young", hat: "purple", shirt: "blue" },
];

/** Those of `shapes` that are eyes, or all but the eyes; a group stays as far as something is left in it. */
function split(shapes: Shape[], eyes: boolean): Shape[] {
  return shapes.flatMap((shape): Shape[] => {
    if (shape.part === "badge") return [];
    if (shape.part === "eyes") return eyes ? [shape] : [];
    if (shape.kind !== "group") return eyes ? [] : [shape];
    const children = split(shape.children, eyes);
    return children.length ? [{ ...shape, children }] : [];
  });
}

const Self = memo(function Self({ look, thinks }: { look: HeinzelLook; thinks: boolean }) {
  const theme = useAvatarTheme();
  const shapes = heinzelShapes({ ...look, theme: look.theme ?? theme, state: thinks ? "thinking" : "idle" });
  const accessories = parseAccessories(look.accessories);
  // Behind sunglasses the eyes can't be a layer above everything else: then the head is one picture.
  const apart = !accessories.includes("sunglasses");
  const box = viewBox(look.age, "bust", accessories);
  return (
    <span className="hz-at-work-self">
      <svg viewBox={box} aria-hidden="true">
        <Parts shapes={apart ? split(shapes, false) : shapes.filter((shape) => shape.part !== "badge")} />
      </svg>
      {apart && (
        <svg viewBox={box} aria-hidden="true" className="hz-at-work-eyes">
          <Parts shapes={split(shapes, true)} />
        </svg>
      )}
    </span>
  );
});

/** Whether it moves right now: all the time at first, later only now and then. */
function useMoves(since: number): boolean {
  const [moves, setMoves] = useState(true);
  const began = useRef(since);
  useEffect(() => {
    let timer: number | undefined;
    const rest = () => {
      setMoves(false);
      timer = window.setTimeout(move, RESTS_MS);
    };
    const move = () => {
      setMoves(true);
      timer = window.setTimeout(rest, MOVES_MS);
    };
    timer = window.setTimeout(rest, Math.max(MOVES_MS, began.current + LIVELY_MS - Date.now()));
    return () => window.clearTimeout(timer);
  }, []);
  return moves;
}

export const HeinzelAtWork = memo(function HeinzelAtWork({
  look,
  does,
  since,
  className,
}: {
  look: HeinzelLook;
  does: Picture;
  /** When the work began, by this window's clock; read once, so another answer needs another `key`. */
  since: number;
  className?: string;
}) {
  const moves = useMoves(since);
  return (
    <span
      aria-hidden="true"
      data-picture={does}
      data-moves={moves ? "" : undefined}
      className={cn("hz-at-work", className)}
    >
      <Self look={look} thinks={does === "think"} />
      {does === "think" && [1, 2, 3].map((dot) => <i key={dot} className={`hz-at-work-dot hz-at-work-dot-${dot}`} />)}
      {does === "helpers" &&
        HELPERS.map((helper, index) => (
          <span key={helper.hat} className={`hz-at-work-helper hz-at-work-helper-${index + 1}`}>
            <HeinzelAvatar view="bust" {...helper} className="size-full" />
          </span>
        ))}
      {HOLDS[does].map((prop) => (
        <svg key={prop} viewBox="0 0 48 48" aria-hidden="true" className={`hz-at-work-prop hz-at-work-${prop}`}>
          <Parts shapes={PROPS[prop]} />
        </svg>
      ))}
    </span>
  );
});
