// A photo before it leaves the page: drawn anew, so that where it was taken and with which camera stay behind, a HEIC
// becomes a JPEG where the browser can read one (WebKit), and a photo of 12 megapixels goes up in a moment.
const LONGEST = 3000;
const SMALL = 240;
const QUALITY = 0.9;

export const isPicture = (file: { type: string; name: string }): boolean =>
  file.type.startsWith("image/") || /\.(jpe?g|png|heic|heif|webp|gif|avif|tiff?|bmp)$/i.test(file.name);

const isHeic = (file: { type: string; name: string }): boolean =>
  /^image\/hei[cf]/.test(file.type) || /\.hei[cf]$/i.test(file.name);

/** Whether nothing was drawn: macOS may hand out an empty HEIC and call it a success. */
function blank(canvas: HTMLCanvasElement): boolean {
  const dots = canvas.getContext("2d")?.getImageData(0, 0, canvas.width, canvas.height).data;
  return !dots || dots.every((value) => value === 255);
}

function drawn(source: ImageBitmap, longest: number): HTMLCanvasElement {
  const scale = Math.min(1, longest / Math.max(source.width, source.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(source.width * scale));
  canvas.height = Math.max(1, Math.round(source.height * scale));
  const paper = canvas.getContext("2d");
  if (!paper) throw new Error("no canvas");
  paper.fillStyle = "#fff"; // a JPEG has no see-through: what was, would turn black
  paper.fillRect(0, 0, canvas.width, canvas.height);
  paper.imageSmoothingQuality = "high";
  paper.drawImage(source, 0, 0, canvas.width, canvas.height);
  return canvas;
}

export type Prepared = { file: Blob; name: string; shown: string };

/** The photo as it goes to hz, and a small picture for its tile. One that can't be read here goes as it is. */
export async function preparePicture(file: File, small: (shown: string) => void): Promise<Prepared> {
  let source: ImageBitmap;
  try {
    source = await createImageBitmap(file);
  } catch {
    return { file, name: file.name, shown: "" };
  }
  try {
    const tile = drawn(source, SMALL);
    // hz refuses it then and says what to do; a white sheet in its place would be a lie.
    if (isHeic(file) && blank(tile)) return { file, name: file.name, shown: "" };
    const shown = tile.toDataURL("image/jpeg", 0.8);
    small(shown);
    // A screenshot's words stay sharp as they are, and hz draws it anew as well.
    if (file.type === "image/png" && Math.max(source.width, source.height) <= LONGEST)
      return { file, name: file.name, shown };
    const canvas = drawn(source, LONGEST);
    const photo = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", QUALITY));
    canvas.width = 0; // Safari keeps a canvas's memory until it is told
    if (!photo) return { file, name: file.name, shown };
    return { file: photo, name: `${file.name.replace(/\.[^.]*$/, "") || "Photo"}.jpg`, shown };
  } finally {
    source.close();
  }
}
