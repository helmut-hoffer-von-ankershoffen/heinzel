import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";
import {
  ALBUM_URL,
  albumCredit,
  albumShareTarget,
  BAND_URL,
  EXTENDED_URL,
  SET_TRACK_URLS,
  SET_URL,
  SHARES_ALBUM,
  TRACK_URLS,
} from "./album-links";
import { albumByID, FIRST_ALBUM } from "./albums";

type Entry = { id: string; tracks: { id: string; position: number; title: string }[] };
const { albums } = JSON.parse(readFileSync(join(process.cwd(), "../desktop/src/album-catalog.json"), "utf8")) as {
  albums: Entry[];
};
const entry = (id: string): Entry => {
  const found = albums.find((album) => album.id === id);
  if (!found) throw new Error(`Missing ${id}`);
  return found;
};
const catalog = entry(FIRST_ALBUM.id);
const set = albumByID("stay-close-until-we-see-the-light");

it("has a public SoundCloud page for every catalog track but the Extended Version (q0h28)", () => {
  const gaps: readonly string[] = SHARES_ALBUM;
  const ids = catalog.tracks
    .map((track) => track.id)
    .filter((id) => id !== "berlin-evening-extended" && !gaps.includes(id));
  expect(Object.keys(TRACK_URLS).sort()).toEqual([...ids].sort());
  for (const url of Object.values(TRACK_URLS))
    expect(url).toMatch(/^https:\/\/soundcloud\.com\/latentheinzels\/[a-z0-9-]+$/);
  expect(new Set(Object.values(TRACK_URLS)).size).toBe(ids.length);
});

it("shares the current track, the Extended Version on YouTube Music, and the album otherwise", () => {
  expect(albumShareTarget(FIRST_ALBUM, "paris-afternoon-to-evening", "Paris Interlude: Afternoon to Evening")).toEqual({
    title: "Paris Interlude: Afternoon to Evening",
    url: "https://soundcloud.com/latentheinzels/paris-interlude-afternoon-to-evening-3",
  });
  expect(albumShareTarget(FIRST_ALBUM, "berlin-evening-extended", "Berlin Evening").url).toBe(EXTENDED_URL);
  expect(EXTENDED_URL).toBe("https://music.youtube.com/watch?v=AvtStYuO79Y");
  expect(albumShareTarget(FIRST_ALBUM, "unknown", "x")).toEqual({ title: "Dreaming of Electric Snow", url: ALBUM_URL });
  expect(albumShareTarget(FIRST_ALBUM, null, "x").url).toBe(ALBUM_URL);
  for (const id of SHARES_ALBUM) expect(albumShareTarget(FIRST_ALBUM, id, "x").url).toBe(ALBUM_URL);
});

it("gives every track of the second album its own numbered page, in the catalog's order", () => {
  const { tracks } = entry(set.id);
  expect(SET_URL).toBe(`https://latent-heinzels.com/${set.id}/`);
  expect(SET_TRACK_URLS).toEqual(
    Object.fromEntries(tracks.map(({ id, position }) => [id, `${SET_URL}movie/${position}/`])),
  );
  for (const { id, title } of tracks)
    expect(albumShareTarget(set, id, title)).toEqual({ title, url: SET_TRACK_URLS[id] });
});

it("shares and opens the picked album's own pages, never the other one's", () => {
  for (const track of [null, undefined, "unknown", "berlin-morning"]) {
    expect(albumShareTarget(set, track, "x")).toEqual({ title: "Stay Close Until We See the Light", url: SET_URL });
    expect(albumCredit(set, track)).toEqual({ url: SET_URL, track: false });
  }
  expect(albumShareTarget(FIRST_ALBUM, "tokyo-bounce", "x").url).toBe(ALBUM_URL);
  expect(albumCredit(set, "tokyo-bounce")).toEqual({ url: `${SET_URL}movie/3/`, track: true });
  expect(albumCredit(FIRST_ALBUM, "berlin-morning")).toEqual({ url: BAND_URL, track: false });
});
