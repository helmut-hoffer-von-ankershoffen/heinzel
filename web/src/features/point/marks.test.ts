import { expect, it } from "vitest";
import { drawMarks, type Mark, widthAt } from "./marks";

/** Notes every stroke as it would reach the canvas. */
function paper() {
  const strokes: { colour: unknown; width: number; path: string }[] = [];
  let path = "";
  const context = {
    lineWidth: 0,
    lineCap: "butt" as CanvasLineCap,
    lineJoin: "miter" as CanvasLineJoin,
    strokeStyle: "" as string | CanvasGradient | CanvasPattern,
    save: () => {},
    restore: () => {},
    beginPath: () => {
      path = "";
    },
    moveTo: (x: number, y: number) => {
      path += `M${x},${y}`;
    },
    lineTo: (x: number, y: number) => {
      path += `L${x},${y}`;
    },
    stroke: () => strokes.push({ colour: context.strokeStyle, width: context.lineWidth, path }),
  };
  return { context, strokes };
}

it("draws the marks in order, and a single touch as a dot", () => {
  const marks: Mark[] = [
    {
      tool: "pen",
      width: 4,
      spots: [
        [1, 2],
        [3, 4],
      ],
    },
    { tool: "brush", width: 26, spots: [[5, 6]] },
    { tool: "pen", width: 4, spots: [] },
  ];
  const { context, strokes } = paper();
  drawMarks(context, marks);
  expect(strokes).toEqual([
    { colour: "#ff2d55", width: 4, path: "M1,2L3,4" },
    { colour: "#000000", width: 26, path: "M5,6L5,6" },
  ]);
});

it("covers in the sent picture what the brush covered on a small screen", () => {
  const shown = 0.5;
  const mark: Mark = { tool: "brush", width: widthAt("brush", shown), spots: [[10, 10]] };
  const { context, strokes } = paper();
  drawMarks(context, [mark]); // the picture that is sent has its own size
  expect((strokes[0]?.width ?? 0) * shown).toBe(widthAt("brush", 1));
  expect(widthAt("brush", 2)).toBe(widthAt("brush", 1));
});
