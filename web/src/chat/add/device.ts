// What this device and this app can open for a person: its camera, its photos, its files.
//
// iPhone and iPad (read in WebKit's WKFileUploadPanel, December 2026):
// - `capture` with images opens the camera at once, on the iPad too.
// - `accept="image/*"` brings the system's own small menu: Photo Library, Take Photo, Choose File. No page can skip it.
// - `application/octet-stream` is any file there (`public.data`); beside `image/*` the same menu comes, and its Choose
//   File takes everything.
// - `application/octet-stream` alone brings no menu, but Files.
// - A photo from the library comes as a JPEG; one picked in Files stays a HEIC (./picture turns it).
import { isIOS } from "@/lib/browser";

type Bridge = {
  clientFlavor?: "native" | "electron";
  /** The Swift app opens its file panel for the page. */
  addFiles?: true;
  /** The Swift app may use the camera: only one that declares it to the system says so, and none does yet. */
  camera?: true;
  /** The Swift app takes a screenshot, or on a phone lets one choose from those there are. */
  screenshot?: (way: ShotWay) => Promise<NativeShot | null>;
};
export type ShotWay = "area" | "window";
type NativeShot = { state: "taken" | "given-up" | "not-allowed" | "failed"; picture?: string; type?: string };
const bridge = () => (window as Window & { heinzelDesktop?: Bridge }).heinzelDesktop;

/** The system's camera, straight from a file field: phones and tablets. A desk computer ignores `capture`. */
export const takesWithSystemCamera = () => isIOS() || /Android/.test(navigator.userAgent);

/**
 * A Swift app that may not use the camera. On the iPhone and iPad taking a photo would end it, and the system's own menu
 * for photos offers that too, so there a file field may name no kind of picture: then it opens Files at once.
 */
export const noCamera = (): boolean => bridge()?.clientFlavor === "native" && !bridge()?.camera;

/** Whether a file field here can open Files alone: the app on an iPhone or iPad, as long as it may not use the camera. */
export const filesAlone = (): boolean => isIOS() && noCamera();

/** A Swift app from before `addFiles`: its file field does nothing on a Mac. */
export const oldApp = (): "phone" | "mac" | null =>
  bridge()?.clientFlavor === "native" && !bridge()?.addFiles ? (isIOS() ? "phone" : "mac") : null;

/**
 * Who takes a screenshot here: the Mac app, a phone's app (it shows those one has), or the browser's own chooser. `null`
 * where nobody can: a browser on a phone, a page without a safe address, the Electron app and an older Swift app.
 */
export const screenshotBy = (): "mac" | "phone" | "browser" | null => {
  if (bridge()?.clientFlavor === "native") return bridge()?.screenshot ? (isIOS() ? "phone" : "mac") : null;
  if (bridge() || takesWithSystemCamera()) return null;
  return typeof navigator.mediaDevices?.getDisplayMedia === "function" ? "browser" : null;
};
export const nativeScreenshot = async (way: ShotWay): Promise<NativeShot | null> =>
  (await bridge()?.screenshot?.(way)) ?? null;

export async function hasCamera(): Promise<boolean> {
  if (noCamera()) return false;
  if (takesWithSystemCamera()) return true;
  if (bridge()?.clientFlavor === "electron" || !navigator.mediaDevices?.getUserMedia) return false;
  try {
    return (await navigator.mediaDevices.enumerateDevices()).some((device) => device.kind === "videoinput");
  } catch {
    return false;
  }
}
