// What a diagram takes from the theme the person has chosen. The drawing is a picture and knows nothing of the page's
// styles, so it is drawn anew when these change.
import { useSyncExternalStore } from "react";

const TAKES = {
  ground: "--color-card",
  ink: "--color-foreground",
  quiet: "--color-muted-foreground",
  soft: "--color-accent",
  line: "--color-border",
  accent: "--color-primary",
  first: "--color-series-1",
  second: "--color-series-2",
  third: "--color-series-3",
  fourth: "--color-series-4",
  fifth: "--color-series-5",
} as const;

export type Look = Readonly<Record<keyof typeof TAKES, string>> & { readonly dark: boolean };

function read(): Look {
  const root = document.documentElement;
  const style = getComputedStyle(root);
  const taken = Object.entries(TAKES).map(([name, token]) => [name, style.getPropertyValue(token).trim()]);
  return {
    ...(Object.fromEntries(taken) as Record<keyof typeof TAKES, string>),
    dark: root.classList.contains("dark"),
  };
}

let now: Look | null = null;
let watching: MutationObserver | null = null;
const hear = new Set<() => void>();

/** A change of variant fades for two seconds: what is read before its end is a colour on the way. */
function look(): Look {
  if (now && document.documentElement.classList.contains("theme-shift")) return now;
  const next = read();
  if (!now || JSON.stringify(next) !== JSON.stringify(now)) now = next;
  return now;
}

function subscribe(changed: () => void): () => void {
  hear.add(changed);
  if (!watching) {
    watching = new MutationObserver(() => {
      for (const one of hear) one();
    });
    watching.observe(document.documentElement, { attributes: true, attributeFilter: ["class", "style"] });
  }
  return () => {
    hear.delete(changed);
    if (hear.size > 0) return;
    watching?.disconnect();
    watching = null;
  };
}

export const useLook = (): Look => useSyncExternalStore(subscribe, look);
