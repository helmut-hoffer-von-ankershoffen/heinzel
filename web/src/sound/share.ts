// Share a public link with the platform's own sheet: the native host's (NSSharingServicePicker on a Mac,
// UIActivityViewController on iOS), else the browser's Web Share; where neither exists the link is copied and a short
// notice says so.
import { t } from "@/i18n";

type ShareBridge = { share?: (request: { title: string; url: string }) => Promise<boolean> };
const host = () => (window as Window & { heinzelDesktop?: ShareBridge }).heinzelDesktop;

export type ShareOutcome = "shared" | "cancelled" | "copied" | "failed";

export async function shareLink(target: { title: string; url: string }, platform = navigator): Promise<ShareOutcome> {
  const native = host()?.share;
  if (typeof native === "function") {
    try {
      return (await native({ title: target.title, url: target.url })) ? "shared" : "cancelled";
    } catch {
      // The host could not show its sheet: copy instead.
    }
  } else if (typeof platform.share === "function") {
    try {
      await platform.share({ title: target.title, url: target.url });
      return "shared";
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === "AbortError") return "cancelled";
    }
  }
  try {
    await platform.clipboard.writeText(target.url);
    notice(t("sound.shareCopied"));
    return "copied";
  } catch {
    notice(t("sound.shareFailed"));
    return "failed";
  }
}

let current: HTMLElement | null = null;
/** A short, polite notice at the bottom of the window; the next one replaces it. */
function notice(text: string): void {
  current?.remove();
  const element = document.createElement("div");
  element.setAttribute("role", "status");
  element.setAttribute("aria-label", text);
  element.textContent = text;
  element.className =
    "viewport-popover fixed bottom-4 left-1/2 z-(--layer-popover) -translate-x-1/2 rounded-lg border border-border bg-popover px-3 py-1.5 text-ui-sm shadow-lg";
  document.body.append(element);
  current = element;
  window.setTimeout(() => {
    element.remove();
    if (current === element) current = null;
  }, 2500);
}
