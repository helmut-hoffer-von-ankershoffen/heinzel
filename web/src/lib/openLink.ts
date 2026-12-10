// One way to open a link (syexk): the host's built-in browser first (the desktop app and the Swift shell both expose
// `heinzelDesktop.browser`), else a new browser tab without opener or referrer. Only http(s) links are opened; the
// hosts keep their own user-gesture checks.
import { requestMenuAction } from "@/about/menu";
import { conferenceProvider } from "@/lib/conferenceLink";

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
 * Whether the host's built-in browser can show `url`: it loads public https pages only and leaves anything else as an
 * empty New tab (279a7); a meeting join page hands off to its own app (zoommtg: and the like), which the built-in
 * browser never reaches (pp0x). Those go to the system instead.
 */
export const builtInBrowserTakes = (url: string): boolean => {
  try {
    return new URL(url).protocol === "https:" && conferenceProvider(url) === null;
  } catch {
    return false;
  }
};

/**
 * Open `url` where this app browses: a new tab of the host's built-in browser, whose panel then shows (also when the
 * host refuses the tab, every tab in use, so the person sees why); without a host, a new browser tab. Says where it
 * went; anything but http(s) is refused. A link the built-in browser cannot show (plain http, a meeting join link)
 * opens through `window.open`, which both hosts hand to the system browser (and from there to the meeting app); it is
 * called before any await so the click still counts as the person's gesture.
 */
export async function openLink(url: string): Promise<"app" | "window" | "refused"> {
  if (!web(url)) return "refused";
  const host = bridge();
  if (!host || !builtInBrowserTakes(url)) {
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
