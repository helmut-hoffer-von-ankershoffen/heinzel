import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Playhead } from "@/sound/beat";
import type { PlayheadSource } from "@/sound/playhead";
import { useBeatHops } from "./useBeatHops";

let frames: FrameRequestCallback[] = [];
let reduced = false;
const media = new Set<() => void>();

beforeEach(() => {
  frames = [];
  reduced = false;
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => frames.push(callback));
  vi.spyOn(window, "cancelAnimationFrame").mockImplementation((id) => {
    frames[id - 1] = () => undefined;
  });
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        get matches() {
          return reduced;
        },
        media: query,
        addEventListener: (_: string, listener: () => void) => media.add(listener),
        removeEventListener: (_: string, listener: () => void) => media.delete(listener),
      }) as unknown as MediaQueryList,
  );
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  media.clear();
  delete (document as { visibilityState?: DocumentVisibilityState }).visibilityState;
});

/** Run the frames requested so far, at `now`. */
function tick(now: number) {
  const due = frames;
  frames = [];
  act(() => {
    for (const frame of due) frame(now);
  });
}

function setup(playhead: Playhead | null) {
  const stage = document.createElement("div");
  const row = document.createElement("div");
  stage.append(row);
  const figures = [0, 1, 2].map(() => row.appendChild(document.createElement("div")));
  const source = (head: Playhead | null): PlayheadSource => ({
    ref: { current: head },
    present: head !== null,
    playing: head?.playing ?? false,
  });
  const view = renderHook(({ current }) => useBeatHops({ current: figures }, current, stage, true), {
    initialProps: { current: source(playhead) },
  });
  return { figures, rerender: (head: Playhead | null) => view.rerender({ current: source(head) }) };
}

const grid = { bpm: 120, offsetSeconds: 0 };
const playing: Playhead = { playing: true, position: 0, at: 0, grid, key: "berlin-lunch" };

describe("useBeatHops", () => {
  it("hops each figure on the playback position while it plays, with transforms only", () => {
    const { figures } = setup(playing);
    // 125 ms after the start: a quarter of a beat, the half-beat Heinzel at the top of its hop.
    tick(125);
    expect(figures[1]?.style.transform).toBe("translate3d(0px, -6px, 0px)");
    expect(figures[0]?.style.transform).toBe("translate3d(0px, -7.07px, 0px)");
    expect(figures[0]?.style.top).toBe("");
    expect(frames).toHaveLength(1);
  });

  it("stands still when paused and follows a seek", () => {
    const { figures, rerender } = setup(playing);
    tick(125);
    rerender({ ...playing, playing: false });
    for (const figure of figures) expect(figure.style.transform).toBe("");
    tick(500);
    for (const figure of figures) expect(figure.style.transform).toBe("");
    // Play again from a seek to 30.125 s: the hops are where the music is, not where the clock was.
    rerender({ ...playing, position: 30.125, at: 0 });
    tick(0);
    expect(figures[1]?.style.transform).toBe("translate3d(0px, -6px, 0px)");
  });

  it("does not hop under reduced motion, and stops when the person turns it on", () => {
    reduced = true;
    const { figures, rerender } = setup(playing);
    expect(frames).toHaveLength(0);
    for (const figure of figures) expect(figure.style.transform).toBe("");
    reduced = false;
    rerender({ ...playing, key: "again", playing: false });
    rerender({ ...playing, key: "again" });
    tick(125);
    expect(figures[1]?.style.transform).not.toBe("");
    reduced = true;
    act(() => {
      for (const listener of media) listener();
    });
    for (const figure of figures) expect(figure.style.transform).toBe("");
  });

  it("schedules nothing while the tab is hidden and resumes when it shows", () => {
    const { figures } = setup(playing);
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    tick(125);
    for (const figure of figures) expect(figure.style.transform).toBe("");
    expect(frames).toHaveLength(0);
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    tick(125);
    expect(figures[1]?.style.transform).toBe("translate3d(0px, -6px, 0px)");
  });

  it("stands still with nothing playing", () => {
    const { figures } = setup(null);
    expect(frames).toHaveLength(0);
    for (const figure of figures) expect(figure.style.transform).toBe("");
  });
});
