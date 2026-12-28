import { isIOS } from "@/lib/browser";

type Bridge = { clientFlavor?: "native" | "electron" };

/** Which screen this page is on, for the Heinzel that answers: on a phone it writes short (ADR 0229). */
export function screen(): "iphone-app" | "ipad-app" | "mac-app" | "desktop-app" | "phone-browser" | "browser" {
  const flavor = (window as Window & { heinzelDesktop?: Bridge }).heinzelDesktop?.clientFlavor;
  const agent = navigator.userAgent;
  if (flavor === "electron") return "desktop-app";
  if (flavor === "native") return /iPhone|iPod/.test(agent) ? "iphone-app" : isIOS() ? "ipad-app" : "mac-app";
  return /iPhone|iPod|Android.*Mobile/.test(agent) ? "phone-browser" : "browser";
}
