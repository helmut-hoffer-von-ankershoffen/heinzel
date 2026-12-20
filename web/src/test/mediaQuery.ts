import { vi } from "vitest";

// jsdom's MediaQueryList inherits its event listeners. Spreading it loses them and breaks the theme effect.
// Override only the query result. setup.ts restores stubbed globals even when a test fails.
export function stubMediaMatches(matches: (query: string) => boolean) {
  const matchMedia = window.matchMedia.bind(window);
  vi.stubGlobal("matchMedia", (query: string) =>
    Object.defineProperty(matchMedia(query), "matches", { value: matches(query), configurable: true }),
  );
}
