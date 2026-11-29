// What the sidebar Heinzels hop to, read from the shared playback state: the native album's real position (Electron
// and the Mac and iOS apps report it through the album bridge, on change and while playing) with its measured beat
// grid, or a stream in a host's frame, whose position and tempo the page cannot know (a gentle bob). Layered
// soundscapes are analysed live in the page, so they have no playhead here. Read-only: it never acts on the player.
import { type RefObject, useEffect, useRef } from "react";
import { useOwnAudio } from "@/audio/own";
import { type AlbumSnapshot, albumStateAt, nativeAlbum, useAlbum } from "./album";
import { gridFor, type Playhead, type PlayheadReport, playheadAt } from "./beat";
import { type SoundState, useSound } from "./store";

/** The report of what plays, or null when nothing the Heinzels hop to is in effect. */
export function playheadReport(
  album: AlbumSnapshot | null,
  sound: Pick<SoundState, "albumSelected">,
  native: boolean,
  frame: string | null,
): PlayheadReport | null {
  const trackID = album?.media?.selectedTrackID ?? null;
  if (native && sound.albumSelected && album && trackID && (album.active || album.playing)) {
    const position = album.positionSeconds;
    return {
      playing: album.playing,
      position: typeof position === "number" && Number.isFinite(position) ? Math.max(0, position) : 0,
      key: trackID,
      grid: gridFor(trackID),
    };
  }
  if (frame !== null) return { playing: true, position: 0, key: `frame:${frame}`, grid: null };
  return null;
}

export type PlayheadSource = {
  /** The playhead for the frame loop, re-anchored on every host report. */
  readonly ref: RefObject<Playhead | null>;
  /** Whether there is one (the figures stand), and whether it plays (they hop). */
  readonly present: boolean;
  readonly playing: boolean;
};

export function usePlayhead(): PlayheadSource {
  const album = useAlbum();
  const sound = useSound();
  const own = useOwnAudio();
  const ref = useRef<Playhead | null>(null);
  const report = playheadReport(album, sound, nativeAlbum(), own.mode === "frame" ? own.label : null);
  // An album position is anchored when its answer arrived, not when React got to render it: a render that lags on a
  // busy page would otherwise put every hop that much behind the music. A frame's stream has no position to lag.
  const at = report && !report.key.startsWith("frame:") ? albumStateAt() : null;
  // Every render may carry a new report; `playheadAt` keeps the anchor when it only repeats the last one.
  useEffect(() => {
    ref.current = report ? playheadAt(ref.current, report, at ?? performance.now()) : null;
  });
  return { ref, present: report !== null, playing: report?.playing ?? false };
}
