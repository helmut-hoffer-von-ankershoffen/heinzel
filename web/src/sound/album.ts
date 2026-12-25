// Native album downloads are independent of the tab's playback intent.
import { useEffect, useSyncExternalStore } from "react";
import { ALBUMS, type Album, albumByID, FIRST_ALBUM } from "./albums";

/** Host approval binds the selected extended take to these exact bytes. */
export const EXTENDED_VIDEO_SHA = "306c4b7f00c9f89aa80b624f7dcaeace22c52a14ece3b3f7a1e9b107d6c0f126";
export type AlbumMedia = {
  albumID: string | null;
  selectedTrackID: string | null;
  tracks: { id: string; title: string }[];
  extendedVideo: { url: string; sha256: string; trackID: string; admission: "local" | "remote" } | null;
};
export type AlbumSnapshot = {
  /** An intentional host session, including paused playback; never download readiness. */
  active?: boolean;
  advancing?: boolean;
  albumArtwork?: boolean;
  media?: AlbumMedia | null;
  volume?: number;
  gain?: number;
  muted?: boolean;
  effectiveGain?: number;
  positionSeconds?: number;
  durationSeconds?: number | null;
  phase: "idle" | "downloading" | "paused" | "cancelled" | "ready" | "failed";
  verified: number;
  total: number;
  verifiedBytes: number;
  receivedBytes?: number;
  totalBytes: number;
  error: string | null;
  title: string;
  playing: boolean;
  repeatMode: "Off" | "Album" | "Track";
};

export type AlbumAction =
  | "volume"
  | "catalog"
  | "cover"
  | "select"
  | "seek"
  | "status"
  | "play"
  | "releasePlayback"
  | "pausePlayback"
  | "pauseDownload"
  | "resumeDownload"
  | "cancelDownload"
  | "previous"
  | "next"
  | "toggle"
  | "repeat"
  | "picker"
  | "openVideo";

export type AlbumWatchGeometry = { width: number; viewportWidth: number };
export type AlbumOptions =
  | AlbumWatchGeometry
  | { trackID: string; seconds?: number }
  | { albumID: string }
  | { gain: number };
type AlbumBridge = {
  album?: (action: AlbumAction, geometry?: AlbumOptions) => Promise<AlbumSnapshot>;
  /** The ids of the albums this app can play; an app from before there were two says nothing. */
  albums?: readonly string[];
  clientFlavor?: string;
  albumRelease?: boolean;
};
const bridge = () => (window as Window & { heinzelDesktop?: AlbumBridge }).heinzelDesktop;
export const nativeAlbum = (): boolean => typeof bridge()?.album === "function";
/** The albums to pick from here, newest first: the ones this app can play. */
export function hostAlbums(): readonly Album[] {
  if (!nativeAlbum()) return [];
  const named = bridge()?.albums;
  return named ? ALBUMS.filter(({ id }) => named.includes(id)) : [FIRST_ALBUM];
}

const blank: AlbumSnapshot = {
  phase: "idle",
  verified: 0,
  total: 0,
  verifiedBytes: 0,
  totalBytes: 0,
  error: null,
  title: "",
  playing: false,
  repeatMode: "Off",
};
let snapshot: AlbumSnapshot | null = null;
export const albumState = (): AlbumSnapshot | null => snapshot;
/** The album picked: the one the host has, or was just asked for. */
export const pickedAlbum = (): Album => albumByID(snapshot?.media?.albumID);
/** When the current snapshot's position was taken (a `performance.now()` time): never as late as a render. */
let snapshotAt = 0;
export const albumStateAt = (): number => snapshotAt;
let generation = 0;
let dismissed = false;
let pendingActions = 0;

/** Off is authoritative until another intentional transport action. */
export function dismissAlbum(): void {
  dismissed = true;
  ++generation;
  if (snapshot) snapshot = { ...snapshot, playing: false, active: false };
  emit();
}
const listeners = new Set<() => void>();
const emit = () => {
  for (const listener of listeners) listener();
};

/** Latest request wins; leaving the album context invalidates pending answers. */
export async function albumAction(action: AlbumAction, geometry?: AlbumOptions): Promise<AlbumSnapshot | undefined> {
  const desktop = bridge();
  if (!desktop?.album) return;
  const passive = action === "status" || action === "catalog";
  if (passive && pendingActions) return;
  if (!passive) pendingActions++;
  if (["select", "play", "toggle", "next", "previous"].includes(action)) dismissed = false;
  if (action === "select" && geometry && "trackID" in geometry && snapshot?.media) {
    snapshot = {
      ...snapshot,
      positionSeconds: 0,
      durationSeconds: null,
      media: { ...snapshot.media, selectedTrackID: geometry.trackID, extendedVideo: null },
    };
    snapshotAt = performance.now();
    emit();
  }
  // Another album: its title and cover show at once, and the last one's tracks go.
  if (action === "play" && geometry && "albumID" in geometry && snapshot?.media?.albumID !== geometry.albumID) {
    snapshot = {
      ...(snapshot ?? blank),
      title: "",
      error: null,
      positionSeconds: 0,
      durationSeconds: null,
      media: { albumID: geometry.albumID, selectedTrackID: null, tracks: [], extendedVideo: null },
    };
    snapshotAt = performance.now();
    emit();
  }
  const request = ++generation;
  const sentAt = performance.now();
  try {
    const answer = await (geometry ? desktop.album(action, geometry) : desktop.album(action));
    if (request === generation && desktop === bridge()) {
      snapshot = dismissed ? { ...answer, playing: false, active: false } : answer;
      // A status read takes the position as the host receives it; a busy page may process the answer much later.
      // An action's answer follows the host's own work (loading, seeking), so its position is the later one.
      snapshotAt = action === "status" ? sentAt : performance.now();
      emit();
    }
    return request === generation ? (snapshot ?? undefined) : undefined;
  } catch {
    if (request === generation && desktop === bridge()) {
      snapshot = {
        ...(snapshot ?? blank),
        playing: dismissed ? false : (snapshot?.playing ?? false),
        phase: "failed",
        error: "Album unavailable. Try Play again.",
      };
      emit();
    }
  } finally {
    if (!passive) pendingActions--;
  }
}

/** Play this album: from where it was if it is the one picked, else from its first track. */
export const playAlbum = (albumID: string) =>
  bridge()?.albums ? albumAction("play", { albumID }) : albumAction("play");

/** Off and source changes relinquish the native iOS session, including system controls. */
export function releaseAlbumPlayback() {
  return albumAction(bridge()?.albumRelease ? "releasePlayback" : "pausePlayback");
}

export function leaveAlbum(): void {
  dismissed = false;
  ++generation;
  snapshot = null;
  emit();
}

const change = () => {
  void albumAction("status");
};
const foreground = () => {
  if (document.visibilityState === "visible") change();
};
export function restoreAlbumFromHost() {
  dismissed = false;
  change();
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  if (listeners.size === 1) {
    window.addEventListener("heinzel-album-change", change);
    window.addEventListener("heinzel-album-widget-playback", restoreAlbumFromHost);
    window.addEventListener("pageshow", change);
    document.addEventListener("visibilitychange", foreground);
  }
  // Each subscriber has a stable listener; remove the event with the last subscription.
  return () => {
    listeners.delete(listener);
    if (!listeners.size) {
      ++generation;
      window.removeEventListener("heinzel-album-change", change);
      window.removeEventListener("heinzel-album-widget-playback", restoreAlbumFromHost);
      window.removeEventListener("pageshow", change);
      document.removeEventListener("visibilitychange", foreground);
    }
  };
};
export function useAlbumPosition(awaitingDuration: boolean, playing: boolean) {
  useEffect(() => {
    if (!awaitingDuration && (!playing || bridge()?.clientFlavor === "electron")) return;
    const timer = window.setInterval(change, 1000);
    return () => window.clearInterval(timer);
  }, [awaitingDuration, playing]);
}

/** `pickedAlbum`, following every change. */
export const usePickedAlbum = (): Album => useSyncExternalStore(subscribe, pickedAlbum);

export function useAlbum() {
  useEffect(() => {
    void albumAction("status");
  }, []);
  return useSyncExternalStore(subscribe, () => snapshot);
}
