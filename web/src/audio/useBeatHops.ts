// The Swarm's three Heinzels hopping on the beat of what plays (`usePlayhead`): one frame loop that writes one transform
// per figure and reads no layout per frame. It runs only while the playhead plays, the stage is on screen and the tab
// visible, and never under reduced motion; whenever it stops the figures stand still.
import { type RefObject, useEffect } from "react";
import { hops } from "@/sound/beat";
import type { PlayheadSource } from "@/sound/playhead";

/** The strip height the figures were drawn for; a taller stage hops further, as the Swarm's other moves do. */
const STRIP_PX = 80;

export function useBeatHops(
  figures: RefObject<(HTMLElement | null)[]>,
  source: PlayheadSource,
  stage: HTMLElement | null,
  on: boolean,
): void {
  const { ref, playing } = source;
  useEffect(() => {
    if (!on || !playing || !stage) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    const standing = () => (figures.current ?? []).filter((figure): figure is HTMLElement => figure !== null);
    let frame = 0;
    let seen = true;
    let size = 1;
    const write = (moves: readonly string[]) =>
      standing().forEach((figure, index) => {
        figure.style.transform = moves[index] ?? "";
      });
    const paint = (now: number) => {
      frame = 0;
      write(hops(ref.current, now, reduced.matches, size));
      schedule();
    };
    const schedule = () => {
      if (!frame && seen && document.visibilityState !== "hidden" && !reduced.matches)
        frame = requestAnimationFrame(paint);
    };
    const halt = () => {
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
      write([]);
    };
    const resume = () => (seen && document.visibilityState !== "hidden" && !reduced.matches ? schedule() : halt());
    const sight =
      typeof IntersectionObserver === "function"
        ? new IntersectionObserver((entries) => {
            seen = entries.some((entry) => entry.isIntersecting);
            resume();
          })
        : null;
    sight?.observe(stage);
    const fit =
      typeof ResizeObserver === "function"
        ? new ResizeObserver(() => {
            const height = standing()[0]?.parentElement?.clientHeight ?? STRIP_PX;
            size = Math.max(1, Math.min(2.4, height / STRIP_PX));
          })
        : null;
    fit?.observe(stage);
    document.addEventListener("visibilitychange", resume);
    reduced.addEventListener?.("change", resume);
    schedule();
    return () => {
      halt();
      sight?.disconnect();
      fit?.disconnect();
      document.removeEventListener("visibilitychange", resume);
      reduced.removeEventListener?.("change", resume);
    };
  }, [on, playing, stage, ref, figures]);
}
