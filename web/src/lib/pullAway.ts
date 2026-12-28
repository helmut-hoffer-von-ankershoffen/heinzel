// A sheet goes back by hand to the edge it came from, and a card on Today is thrown away to either side: it follows the
// finger or the mouse, and let go it is gone, or springs back (pull.ts says which).
import { CONTROLS } from "./grabStrips";
import { pulls, type Way } from "./pull";

/** Milliseconds it takes to glide out or back. */
const GLIDE = 160;
/** What was taken away needs a moment to be drawn. Still there after it, it was not taken away and comes back. */
const STAYS = 300;

/** Moves one thing sideways with a pull, and back or out of sight when it is let go. */
export function slide(thing: HTMLElement, fades = false) {
  let gliding: (() => void) | null = null;
  let waiting = 0;
  let pulled = 0;
  let ended = false;
  const place = (by: string, glides = false) => {
    thing.style.transition = glides ? `transform ${GLIDE}ms ease-out, opacity ${GLIDE}ms ease-out` : "";
    thing.style.transform = by;
  };
  const seen = () => {
    thing.style.opacity = "";
    thing.style.pointerEvents = "";
  };
  const clear = () => {
    window.clearTimeout(waiting);
    place("");
    seen();
  };
  /** Glide there, then `after`; at once for who wants less motion. */
  const glide = (by: string, after: () => void) => {
    const done = () => {
      gliding = null;
      window.clearTimeout(timer);
      after();
    };
    gliding = done;
    const timer = window.setTimeout(done, GLIDE);
    place(by, true);
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) done();
  };
  const back = () => {
    seen();
    glide("translateX(0px)", clear);
  };
  return {
    follow: (by: number) => {
      pulled = by;
      place(`translateX(${by}px)`);
    },
    back,
    /** Out of sight, then `away`; a promise of it is waited for. */
    out: (way: Way, away: () => unknown) => {
      if (fades) thing.style.opacity = "0";
      thing.style.pointerEvents = "none"; // it lies over its neighbour, and it goes only once
      const beyond = Math.abs(pulled) > thing.offsetWidth; // it is out already: only not back in again
      glide(beyond ? `translateX(${pulled}px)` : `translateX(${way * 100}%)`, () => {
        const going = away();
        if (!(going instanceof Promise)) return clear();
        going.then(
          () => {
            if (!ended) waiting = window.setTimeout(back, STAYS);
          },
          () => {
            if (!ended) back();
          },
        );
      });
    },
    /** Whatever the person does next finds it where it was going. */
    rest: () => gliding?.(),
    clear,
    /** It is off the page: what was waited for moves nothing any more. */
    end: () => {
      ended = true;
      clear();
    },
  };
}

/** Let `sheet`, which came in from the left, be pulled back there; `away` closes it. Returns what stops it. */
export function pullAway(sheet: HTMLElement, away: () => void): () => void {
  const moves = slide(sheet);
  const stop = pulls(sheet, {
    kind: "sheet",
    reach: () => sheet.offsetWidth,
    rest: moves.rest,
    follow: (by) => moves.follow(Math.min(0, by)),
    letGo: (way) => (way < 0 ? moves.out(way, away) : moves.back()),
  });
  return () => {
    moves.rest();
    stop();
    moves.end();
  };
}

/**
 * Let a card be pulled to either side by whatever is not there to be pressed. `away` does what its X does, and is waited
 * for; a card without one, such as a question that waits for a yes or a no, always springs back, and only a finger pulls
 * it. Returns what stops it.
 */
export function pullCard(card: HTMLElement, away: (() => unknown) | null): () => void {
  const moves = slide(card, true);
  const stop = pulls(card, {
    kind: away ? "away" : "back",
    leaves: CONTROLS,
    reach: () => card.offsetWidth,
    rest: moves.rest,
    follow: moves.follow,
    letGo: (way) => (way && away ? moves.out(way, async () => away()) : moves.back()),
  });
  return () => {
    moves.rest();
    stop();
    moves.end();
  };
}
