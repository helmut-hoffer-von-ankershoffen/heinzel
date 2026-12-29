// Draws diagrams beside the page, which goes on meanwhile; one that takes too long is ended together with this worker
// (draw.ts). It holds Mermaid, so nothing of that is loaded before the first diagram, and only from hz itself.
import type { Rgb } from "./paint";
import { type Ask, ready, render } from "./render";

type Scope = {
  onmessage: ((event: MessageEvent<Ask & { id: number }>) => void) | null;
  postMessage: (said: object) => void;
};
const scope = globalThis as unknown as Scope;
const canvas = new OffscreenCanvas(1, 1).getContext("2d", { willReadFrequently: true });

/** Any colour the page may say, such as `oklch(...)`, as three numbers. */
function colour(said: string): Rgb {
  if (!canvas) return [128, 128, 128];
  canvas.clearRect(0, 0, 1, 1);
  canvas.fillStyle = "#808080";
  canvas.fillStyle = said;
  canvas.fillRect(0, 0, 1, 1);
  const [red = 0, green = 0, blue = 0] = canvas.getImageData(0, 0, 1, 1).data;
  return [red, green, blue];
}

scope.onmessage = async ({ data: { id, ...ask } }) => {
  try {
    await ready(ask.text);
    scope.postMessage({ id, began: true });
    scope.postMessage({ id, done: await render(ask, colour) });
  } catch {
    scope.postMessage({ id, done: { why: "none" } });
  }
};
