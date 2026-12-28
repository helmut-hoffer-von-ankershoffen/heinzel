// A drawing as a picture: shown, saved as SVG, or saved as PNG. As a picture it can neither run nor load anything, and
// its styles stay its own.
import type { Drawn } from "./render";

export const shown = (svg: string): string => `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;

/** The drawing on its own ground: in a dark theme its light lines would be lost on a white page. */
export function grounded({ svg, width, height }: Drawn, ground: string): string {
  const [x = 0, y = 0] = (/^<svg[^>]*\sviewBox="([^"]*)"/.exec(svg)?.[1] ?? "").split(/[\s,]+/).map(Number);
  const sheet = `<rect x="${x}" y="${y}" width="${width}" height="${height}" fill="${ground.replace(/[^\w#(),.%/ -]/g, "")}"/>`;
  return svg.replace(/^<svg[^>]*>(?:<title[^>]*>[^<]*<\/title>)?(?:<desc[^>]*>[^<]*<\/desc>)?/, (head) => head + sheet);
}

/** What the title makes for a file's name. */
export const nameOf = (title: string, ending: "svg" | "png"): string =>
  `${
    title
      .replace(/[^\p{L}\p{N}]+/gu, "-")
      .slice(0, 60)
      .replace(/^-+|-+$/g, "") || "diagram"
  }.${ending}`;

/** The most a phone's canvas takes: in one direction, and in all. */
const SIDE = 8_192;
const AREA = 16_000_000;

/** Twice as fine as on the screen, or as fine as a phone can. */
export async function png(drawn: Drawn, ground: string): Promise<Blob> {
  const { width, height } = drawn;
  const scale = Math.min(2, SIDE / width, SIDE / height, Math.sqrt(AREA / (width * height)));
  const picture = new Image();
  picture.src = shown(grounded(drawn, ground));
  await picture.decode();
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.floor(width * scale));
  canvas.height = Math.max(1, Math.floor(height * scale));
  canvas.getContext("2d")?.drawImage(picture, 0, 0, canvas.width, canvas.height);
  const made = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/png"));
  if (!made) throw new Error("no picture");
  return made;
}
