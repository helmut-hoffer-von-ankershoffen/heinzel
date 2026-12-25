import { useCallback, useEffect, useRef, useState } from "react";
import { type AlbumSnapshot, EXTENDED_VIDEO_SHA } from "./album";
import type { Album } from "./albums";

const artwork = import.meta.glob("./album-art/*.webp", { eager: true, query: "?url", import: "default" }) as Record<
  string,
  string
>;
/** The bundled art of a track, or of an album by its own id: its cover. */
export function albumStill(id: string): string | undefined {
  return artwork[`./album-art/${id}.webp`];
}
export function approvedFilm(album: AlbumSnapshot | null): string | undefined {
  const media = album?.media;
  const film = media?.extendedVideo;
  if (
    !film ||
    film.sha256 !== EXTENDED_VIDEO_SHA ||
    film.trackID !== media?.selectedTrackID ||
    media.selectedTrackID !== "berlin-evening-extended"
  )
    return;
  try {
    const url = new URL(film.url);
    if (url.username || url.password) return;
    if (film.admission === "local" && film.url === `heinzel-album://film/${EXTENDED_VIDEO_SHA}.mp4`) return film.url;
    if (
      film.admission === "remote" &&
      url.protocol === "https:" &&
      !url.search &&
      !url.hash &&
      url.pathname.split("/").at(-1) === `${EXTENDED_VIDEO_SHA}.mp4`
    )
      return film.url;
  } catch {
    /* Unapproved media has no visible video. */
  }
}
/**
 * What plays, in a frame of one shape for every track: the art shows whole in it, a square cover as an upright poster,
 * and its own colours, blurred, fill the sides. Without a track (`album` null) it is the cover of `of`.
 */
export function AlbumVisual({ album, of }: { album: AlbumSnapshot | null; of: Album }) {
  const id = album?.media?.selectedTrackID;
  const poster = id ? albumStill(id) : undefined;
  const still = poster ?? albumStill(of.id);
  const film = approvedFilm(album);
  const [failed, setFailed] = useState<string>();
  const video = useRef<HTMLVideoElement>(null);
  const synchronize = useCallback(() => {
    const element = video.current;
    const position = album?.positionSeconds;
    if (!element || typeof position !== "number" || !Number.isFinite(position)) return;
    const target = Math.max(0, Number.isFinite(element.duration) ? Math.min(position, element.duration) : position);
    if (Math.abs(element.currentTime - target) > 0.5) element.currentTime = target;
  }, [album?.positionSeconds]);
  useEffect(() => {
    synchronize();
  }, [synchronize]);
  useEffect(() => {
    const element = video.current;
    if (!element) return;
    synchronize();
    element.muted = true;
    if (album?.playing) void element.play().catch(() => setFailed(film));
    else element.pause();
  }, [album?.playing, film, synchronize]);
  return (
    <div className="relative aspect-video w-full min-w-0 overflow-hidden bg-muted">
      {still && (
        <div
          aria-hidden
          className="absolute -inset-4 bg-cover bg-center opacity-60 blur-xl"
          style={{ backgroundImage: `url("${still}")` }}
        />
      )}
      {film && failed !== film ? (
        <video
          ref={video}
          key={film}
          className="relative size-full object-contain"
          src={film}
          poster={still}
          muted
          playsInline
          onLoadedMetadata={synchronize}
          onError={() => setFailed(film)}
        />
      ) : still ? (
        <img className="relative size-full object-contain" src={still} alt={poster ? album?.title : of.title} />
      ) : null}
    </div>
  );
}
