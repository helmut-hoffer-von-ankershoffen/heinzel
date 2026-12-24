// What the person draws on the picture: a pen in a colour that stands out, and a brush that blacks out. A mark is data
// in the picture's own CSS pixels, so undo drops the last one and the sheet can be drawn at any size. The sent picture
// is painted with the marks in it: nothing under the brush leaves the page.
export type Spot = readonly [x: number, y: number];
/** `width` is part of the mark, in the picture's pixels: what the brush covered on screen is what it covers when sent. */
export type Mark = { tool: "pen" | "brush"; width: number; spots: Spot[] };

const PEN = "#ff2d55";
const LOOK = { pen: { colour: PEN, width: 4 }, brush: { colour: "#000000", width: 26 } } as const;
/** The width of a new mark: where the picture is shown small (`zoom` below 1), it is as thick under the finger. */
export const widthAt = (tool: Mark["tool"], zoom: number): number => LOOK[tool].width / Math.min(1, zoom);

type Pen = Pick<
  CanvasRenderingContext2D,
  | "beginPath"
  | "moveTo"
  | "lineTo"
  | "stroke"
  | "save"
  | "restore"
  | "lineWidth"
  | "lineCap"
  | "lineJoin"
  | "strokeStyle"
>;

/** Draw `marks` in order; one spot alone is a dot. */
export function drawMarks(context: Pen, marks: readonly Mark[]): void {
  context.save();
  context.lineCap = "round";
  context.lineJoin = "round";
  for (const { tool, width, spots } of marks) {
    const [first, ...rest] = spots;
    if (!first) continue;
    context.strokeStyle = LOOK[tool].colour;
    context.lineWidth = width;
    context.beginPath();
    context.moveTo(first[0], first[1]);
    for (const [x, y] of rest.length ? rest : [first]) context.lineTo(x, y);
    context.stroke();
  }
  context.restore();
}
