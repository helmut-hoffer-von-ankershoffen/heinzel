// What the person last played in the Mac app, kept across app starts (5325r): the album or a soundscape. The app
// plays it again when it starts, without a click. A browser keeps the rule of store.ts: nothing plays before a click.
import { nativeAlbum, pickedAlbum, playAlbum } from "./album";
import { albumByID } from "./albums";
import { resume, type SoundState, selectAlbum, soundState } from "./store";

const KEY = "hz.sound.last";

export type LastPick = { kind: "album"; album: string } | { kind: "soundscape"; name: string };

type Client = { clientFlavor?: string; clientOS?: string };

/** Only the Mac app restores what played: its workspace may start sound without a click (WorkspaceView.swift). */
export function restoresOnStart(): boolean {
  const client = (window as Window & { heinzelDesktop?: Client }).heinzelDesktop;
  return client?.clientFlavor === "native" && client.clientOS === "macOS";
}

export function readLastPick(): LastPick | null {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? "null") as {
      kind?: unknown;
      album?: unknown;
      name?: unknown;
    } | null;
    // Saved before there were two albums, it names none: the first one.
    if (saved?.kind === "album") return { kind: "album", album: albumByID(saved.album).id };
    if (saved?.kind === "soundscape" && typeof saved.name === "string" && saved.name) {
      return { kind: "soundscape", name: saved.name };
    }
  } catch {
    // nothing remembered
  }
  return null;
}

/** What `sound` plays now, for the next start: the album while it is chosen, a soundscape while it plays. A pause, a
 * stop or Off forgets it, so the next start stays quiet. */
export function pickOf(sound: SoundState, effective: string | null): LastPick | null {
  if (sound.albumSelected) return { kind: "album", album: pickedAlbum().id };
  const name = sound.soundscape ?? effective;
  return sound.started && sound.playing && name ? { kind: "soundscape", name } : null;
}

export function rememberLastPick(sound: SoundState, effective: string | null): void {
  if (!restoresOnStart()) return;
  const pick = pickOf(sound, effective);
  try {
    if (pick) localStorage.setItem(KEY, JSON.stringify(pick));
    else localStorage.removeItem(KEY);
  } catch {
    // the choice just isn't remembered
  }
}

/**
 * On start, play what played when the app last closed: the album, or the soundscape still in effect (one picked
 * elsewhere since is not overridden). Nothing when something already plays.
 */
export function restoreLastPick(effective: string | null): void {
  if (!restoresOnStart()) return;
  const state = soundState();
  if (state.started || state.albumSelected) return;
  const pick = readLastPick();
  if (pick?.kind === "album" && nativeAlbum()) {
    selectAlbum();
    void playAlbum(pick.album);
  } else if (pick?.kind === "soundscape" && pick.name === effective) {
    resume(pick.name);
  }
}
