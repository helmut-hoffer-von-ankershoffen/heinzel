import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";
import { ALBUM_URL, albumShareTarget, EXTENDED_URL, SHARES_ALBUM, TRACK_URLS } from "./album-links";

const catalog = JSON.parse(readFileSync(join(process.cwd(), "../desktop/src/album-catalog.json"), "utf8"))
  .albums[0] as { tracks: { id: string; title: string }[] };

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
  expect(albumShareTarget("paris-afternoon-to-evening", "Paris Interlude: Afternoon to Evening")).toEqual({
    title: "Paris Interlude: Afternoon to Evening",
    url: "https://soundcloud.com/latentheinzels/paris-interlude-afternoon-to-evening-3",
  });
  expect(albumShareTarget("berlin-evening-extended", "Berlin Evening").url).toBe(EXTENDED_URL);
  expect(EXTENDED_URL).toBe("https://music.youtube.com/watch?v=AvtStYuO79Y");
  expect(albumShareTarget("unknown", "x")).toEqual({ title: "Dreaming of Electric Snow", url: ALBUM_URL });
  expect(albumShareTarget(null, "x").url).toBe(ALBUM_URL);
  for (const id of SHARES_ALBUM) expect(albumShareTarget(id, "x").url).toBe(ALBUM_URL);
});
