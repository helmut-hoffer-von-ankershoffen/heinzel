// One way to open a link (syexk): the host's built-in browser first (the desktop app and the Swift shell both expose
// `heinzelDesktop.browser`), else a new browser tab without opener or referrer. Only http(s) links are opened; the
// hosts keep their own user-gesture checks.
import { requestMenuAction } from "@/about/menu";

type Bridge = { browser: (request: Record<string, unknown>) => Promise<unknown> };

function bridge(): Bridge | undefined {
  const value = (window as Window & { heinzelDesktop?: Partial<Bridge> }).heinzelDesktop;
  return typeof value?.browser === "function" ? (value as Bridge) : undefined;
}

/** Whether links open in this app's built-in browser rather than a browser tab. */
export const opensInApp = (): boolean => bridge() !== undefined;

const web = (url: string): boolean => {
  try {
    const { protocol } = new URL(url);
    return protocol === "http:" || protocol === "https:";
  } catch {
    return false;
  }
};

/**
 * Open `url` where this app browses: a new tab of the host's built-in browser, whose panel then shows (also when the
 * host refuses the tab, every tab in use, so the person sees why); without a host, a new browser tab. Says where it
 * went; anything but http(s) is refused.
 */
export async function openLink(url: string): Promise<"app" | "window" | "refused"> {
  if (!web(url)) return "refused";
  const host = bridge();
  if (!host) {
    window.open(url, "_blank", "noopener,noreferrer");
    return "window";
  }
  try {
    await host.browser({ action: "new-tab", url });
  } catch {
    // Every tab in use, or an address the browser refuses: the panel opens and shows its state.
  }
  requestMenuAction("browser-show");
  return "app";
}
