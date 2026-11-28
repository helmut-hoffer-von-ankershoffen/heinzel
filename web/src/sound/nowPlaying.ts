// The system's Now Playing for the page's own player (a YouTube soundscape). The iOS app shows it natively: a
// YouTube player plays in a cross-origin frame, so the page's Media Session cannot describe it there, and the app
// reports it through its bridge instead; system play, pause and stop come back as `heinzel-now-playing-command`.
// A browser gets the page's Media Session metadata and play/pause handlers.
import { useEffect, useRef } from "react";

export type NowPlaying = { title: string; artist: string; playing: boolean };
export type NowPlayingControls = { play: () => void; pause: () => void; stop: () => void };
type Bridge = { nowPlaying?: (state: NowPlaying | null) => Promise<unknown> };

export const COMMAND_EVENT = "heinzel-now-playing-command";
const ACTIONS = ["play", "pause", "stop"] as const;

const bridge = (): Bridge["nowPlaying"] => {
  const value = (window as Window & { heinzelDesktop?: Bridge }).heinzelDesktop?.nowPlaying;
  return typeof value === "function" ? value : undefined;
};
const session = (): MediaSession | undefined => (typeof navigator === "undefined" ? undefined : navigator.mediaSession);

function handle(target: MediaSession, action: MediaSessionAction, handler: MediaSessionActionHandler | null): void {
  try {
    target.setActionHandler(action, handler);
  } catch {
    // An older browser without this action keeps its own controls.
  }
}

/** Describe the player in the system's Now Playing: the app's bridge, else the page's Media Session. */
export function showNowPlaying(state: NowPlaying): void {
  const native = bridge();
  if (native) {
    void native(state).catch(() => undefined);
    return;
  }
  const media = session();
  if (!media) return;
  if ("MediaMetadata" in window)
    media.metadata = new MediaMetadata({
      title: state.title,
      artist: state.artist,
      artwork: [{ src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" }],
    });
  media.playbackState = state.playing ? "playing" : "paused";
}

/** Route the system's play, pause and stop to `controls` until the returned function clears Now Playing. */
export function listenNowPlaying(controls: () => NowPlayingControls): () => void {
  const run = (action: string | undefined) => {
    if (action === "play" || action === "pause" || action === "stop") controls()[action]();
  };
  const native = bridge();
  if (native) {
    const onCommand = (event: Event) => run((event as CustomEvent<{ action?: string }>).detail?.action);
    window.addEventListener(COMMAND_EVENT, onCommand);
    return () => {
      window.removeEventListener(COMMAND_EVENT, onCommand);
      void native(null).catch(() => undefined);
    };
  }
  const media = session();
  if (!media) return () => undefined;
  for (const action of ACTIONS) handle(media, action, () => run(action));
  return () => {
    for (const action of ACTIONS) handle(media, action, null);
    media.metadata = null;
    media.playbackState = "none";
  };
}

/** One Now Playing entry for the player's lifetime; play and pause update it without dropping it. */
export function useNowPlaying(state: NowPlaying, controls: NowPlayingControls): void {
  const latest = useRef(controls);
  latest.current = controls;
  useEffect(() => listenNowPlaying(() => latest.current), []);
  const { title, artist, playing } = state;
  useEffect(() => showNowPlaying({ title, artist, playing }), [title, artist, playing]);
}
