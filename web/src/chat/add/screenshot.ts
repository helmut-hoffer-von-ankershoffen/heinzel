// A picture of the screen for the next message (ADR 0233). The Mac app lets one drag over an area or click a window, a
// phone's app shows the screenshots one has, and a browser opens its own chooser. Nothing is kept but what is returned.
import { t } from "@/i18n";
import { nativeScreenshot, type ShotWay } from "./device";

/** `not-allowed`: macOS lets the app see no screen, so only a window can be chosen. `null`: the person gave up. */
export type Shot = { file: File } | { why: string } | "not-allowed" | null;

let running = false;

const named = (picture: BlobPart, type: string) =>
  new File([picture], `${t("add.shot")}.${type === "image/png" ? "png" : (type.split("/")[1] ?? "png")}`, { type });

/** A page in the background may never play or draw what is shared, so the whole work has one limit. */
const LIMIT_MS = 5000;

/** What stands in the first frame, as a PNG. */
async function frame(video: HTMLVideoElement): Promise<Blob> {
  const seen = new Promise<void>((resolve) => {
    video.onloadeddata = () => resolve();
  });
  await Promise.all([video.play(), seen]);
  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  canvas.getContext("2d")?.drawImage(video, 0, 0);
  const picture = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/png"));
  canvas.width = 0; // Safari keeps a canvas's memory until it is told
  if (!picture) throw new Error("no picture");
  return picture;
}

/** One frame of what the person chose; the browser's sharing ends with it, also when it fails. */
async function fromBrowser(): Promise<Shot> {
  const Controller = (
    window as unknown as { CaptureController?: new () => { setFocusBehavior?: (behavior: string) => void } }
  ).CaptureController;
  const controller = Controller && new Controller();
  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getDisplayMedia({
      video: true,
      audio: false,
      ...(controller && { controller }),
    } as DisplayMediaStreamOptions);
  } catch (reason) {
    // Chrome says "Permission denied by system" when the Mac forbids it, and the same error name when one gives up.
    if (!(reason instanceof DOMException) || reason.name !== "NotAllowedError") return { why: t("add.shot.failed") };
    return /system/i.test(reason.message) ? { why: t("add.shot.blocked") } : null;
  }
  const video = document.createElement("video");
  let limit: number | undefined;
  try {
    try {
      controller?.setFocusBehavior?.("no-focus-change"); // the person stays in the chat
    } catch {
      // Only a window or a tab can take the focus; a whole screen can't, and says so with an error.
    }
    video.muted = true;
    video.playsInline = true;
    video.srcObject = stream;
    const late = new Promise<never>((_, reject) => {
      limit = window.setTimeout(() => reject(new Error("no picture in time")), LIMIT_MS);
    });
    return { file: named(await Promise.race([frame(video), late]), "image/png") };
  } catch {
    return { why: t("add.shot.failed") };
  } finally {
    window.clearTimeout(limit);
    for (const track of stream.getTracks()) track.stop();
    video.srcObject = null;
  }
}

async function fromApp(way: ShotWay): Promise<Shot> {
  const answer = await nativeScreenshot(way);
  if (answer?.state === "given-up") return null;
  if (answer?.state === "not-allowed") return "not-allowed";
  if (answer?.state !== "taken" || !answer.picture) return { why: t("add.shot.failed") };
  const bytes = Uint8Array.from(atob(answer.picture), (letter) => letter.charCodeAt(0));
  return { file: named(bytes, answer.type ?? "image/png") };
}

/** Take one; a second press while the first is still choosing does nothing. */
export async function takeScreenshot(way: ShotWay, app: boolean): Promise<Shot> {
  if (running) return null;
  running = true;
  try {
    return await (app ? fromApp(way) : fromBrowser());
  } catch {
    return { why: t("add.shot.failed") };
  } finally {
    running = false;
  }
}
