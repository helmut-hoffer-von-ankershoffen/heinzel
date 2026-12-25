// The albums the apps play beside the soundscapes, newest first, as the picker lists them. Their tracks, and which of
// the two plays, come from the host (album.ts).
export type Album = {
  readonly id: string;
  readonly title: string;
  /** The second line under the title. */
  readonly line: string;
};

/** What a state saved before there were two albums, and an app that knows no other, means. */
export const FIRST_ALBUM: Album = {
  id: "dreaming-of-electric-snow",
  title: "Dreaming of Electric Snow",
  line: "One winter day in four cities",
};

export const ALBUMS: readonly Album[] = [
  {
    id: "stay-close-until-we-see-the-light",
    title: "Stay Close Until We See the Light",
    line: "A DJ set: 14 midnights",
  },
  FIRST_ALBUM,
];

export const albumByID = (id: unknown): Album => ALBUMS.find((album) => album.id === id) ?? FIRST_ALBUM;
