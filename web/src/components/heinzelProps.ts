// What a Heinzelmännchen has in its hands while one waits for its answer (HeinzelAtWork.tsx): a sheet, a looking glass,
// a pencil, a hammer, an hourglass. Drawn like the figure itself (heinzel.ts), flat and with its colours: the paper and
// the steel of its tray, the wood of its hammer, the brass of its buckle. Each on a square of 48.
import type { Shape } from "./heinzel";

const PAPER = "#FFFFFF";
const STEEL = "#9AA0A6";
const WOOD = "#8D6E63";
const BRASS = "#F2B233";
const INK = "#3D2A16";

const path = (d: string, fill: string): Shape => ({ kind: "path", d, fill });
const line = (d: string, stroke: string, width: number): Shape => ({ kind: "path", d, fill: "none", stroke, width });
const circle = (cx: number, cy: number, r: number, fill: string): Shape => ({ kind: "circle", cx, cy, r, fill });

export const PROPS = {
  /** An open book. */
  book: [
    path("M4 12 Q14 7 24 13 V41 Q14 35 4 40 Z", PAPER),
    path("M44 12 Q34 7 24 13 V41 Q34 35 44 40 Z", PAPER),
    line("M4 12 Q14 7 24 13 V41 Q14 35 4 40 Z M44 12 Q34 7 24 13 V41 Q34 35 44 40 Z", WOOD, 3),
    line("M10 18 Q14 17 18 19 M10 26 Q14 25 18 27 M30 19 Q34 17 38 18 M30 27 Q34 25 38 26", STEEL, 2.5),
  ],
  glass: [
    line("M30 30 L42 42", WOOD, 7),
    circle(20, 20, 15, STEEL),
    circle(20, 20, 11, PAPER),
    line("M14 19 Q15 14 20 13", STEEL, 2.5),
  ],
  sheet: [path("M8 6 H40 V44 H8 Z", PAPER), line("M8 6 H40 V44 H8 Z", STEEL, 3)],
  /** The line that the pencil leaves on the sheet. */
  written: [line("M14 26 H34", INK, 3)],
  above: [line("M14 16 H34", STEEL, 3)],
  pencil: [
    path("M6 42 L9 32 L16 39 Z", INK),
    path("M9 32 L33 8 L40 15 L16 39 Z", BRASS),
    path("M33 8 L36 5 L43 12 L40 15 Z", WOOD),
  ],
  hammer: [line("M24 44 V16", WOOD, 6), path("M10 6 H38 V18 H10 Z", STEEL)],
  hourglass: [
    path("M13 9 H35 Q35 19 26 24 Q35 29 35 39 H13 Q13 29 22 24 Q13 19 13 9 Z", PAPER),
    path("M17 15 H31 Q29 19 24 22 Q19 19 17 15 Z M15 39 Q17 32 24 30 Q31 32 33 39 Z", BRASS),
    line("M10 7 H38 M10 41 H38", WOOD, 5),
  ],
  letter: [path("M5 12 H43 V38 H5 Z", PAPER), line("M5 12 H43 V38 H5 Z M6 13 L24 27 L42 13", STEEL, 3)],
} satisfies Record<string, Shape[]>;
export type Prop = keyof typeof PROPS;
