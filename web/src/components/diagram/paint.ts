// The theme's colours as Mermaid wants them. Only names and mixes: it runs beside the page, where there are no styles.
import type { Look } from "./look";

export type Rgb = readonly [number, number, number];
export const FONT = 'ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif';

const hex = (colour: Rgb) => `#${colour.map((part) => Math.round(part).toString(16).padStart(2, "0")).join("")}`;
const mix = (over: Rgb, under: Rgb, part: number) =>
  hex(over.map((value, at) => value * part + (under[at] ?? 0) * (1 - part)) as unknown as Rgb);
/** Mermaid's lists have twelve places; one left out would come in a colour of its own. */
const twelve = (list: readonly string[]) => Array.from({ length: 12 }, (_, at) => list[at % list.length] ?? "");

/** `colour` reads any colour of the page; `type` is Mermaid's name of the kind of diagram. */
export function paint(look: Look, type: string, colour: (said: string) => Rgb): Record<string, unknown> {
  const [ground, soft] = [colour(look.ground), colour(look.soft)];
  const ink = hex(colour(look.ink));
  const quiet = hex(colour(look.quiet));
  const line = hex(colour(look.line));
  const series = [look.first, look.second, look.third, look.fourth, look.fifth].map(colour);
  const strong = twelve(series.map(hex));
  const pale = twelve(series.map((one) => mix(one, ground, look.dark ? 0.32 : 0.16)));
  const group = mix(soft, ground, 0.4);
  // A frame around some boxes is no box itself: it stays quiet.
  const framed = /^(?:flowchart|graph)/.test(type);
  return {
    darkMode: look.dark,
    fontFamily: FONT,
    fontSize: "14px",
    ...{ background: hex(ground), edgeLabelBackground: hex(ground), lineColor: quiet },
    ...{ primaryColor: hex(soft), mainBkg: hex(soft), primaryBorderColor: quiet, nodeBorder: quiet },
    ...{ primaryTextColor: ink, textColor: ink, nodeTextColor: ink, titleColor: ink },
    ...{
      clusterBkg: group,
      clusterBorder: line,
      compositeTitleBackground: hex(soft),
      altBackground: group,
      compositeBackground: group,
    },
    ...{ noteBkgColor: pale[2], noteBorderColor: strong[2], noteTextColor: ink },
    ...{ borderColorArray: framed ? twelve([line]) : strong, bkgColorArray: framed ? twelve([group]) : pale },
    ...{ cScale: pale, cScaleInv: strong, cScaleLabel: twelve([ink]) },
    ...{ seriesColorArray: twelve(series.map((one) => mix(one, ground, 0.75))), plotColorArray: strong },
    ...{ git: strong, gitInv: twelve([hex(ground)]), gitBranchLabel: twelve([look.dark ? "#000000" : "#ffffff"]) },
    ...{ taskBkgColor: pale[1], taskBorderColor: strong[1], activeTaskBkgColor: pale[2] },
    ...{ activeTaskBorderColor: strong[2], doneTaskBkgColor: hex(soft), doneTaskBorderColor: quiet },
    ...{ critBkgColor: pale[0], critBorderColor: strong[0], critTextColor: ink, taskTextColor: ink },
    ...{ taskTextDarkColor: ink, taskTextOutsideColor: ink, gridColor: line, todayLineColor: hex(colour(look.accent)) },
    ...{ sectionBkgColor: hex(soft), sectionBkgColor2: hex(soft), altSectionBkgColor: hex(ground) },
  };
}
