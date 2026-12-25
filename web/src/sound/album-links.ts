// Public links for the albums. The first album's are listening pages, copied from the band page
// (latent-heinzels.heinzel.team, its "soundcloud" data block) and the site's album ticket
// (docs/overrides/partials/album-ticket.html); the second one's are its own pages on the band's site, one per track.
// Never invent one: a track without its own link shares its album.
import { type Album, FIRST_ALBUM } from "./albums";

/** The band's site, the credit under the first album's title. */
export const BAND_URL = "https://latent-heinzels.heinzel.team/";
export const ALBUM_URL = "https://soundcloud.com/latentheinzels/sets/dreaming-of-electric-snow";
/** The Extended Version is published on YouTube Music, not as its own SoundCloud track. */
export const EXTENDED_URL = "https://music.youtube.com/watch?v=AvtStYuO79Y";

/** Tracks whose own page this repository cannot carry (its address fails the confidentiality check): Share sends the
 * album instead. */
export const SHARES_ALBUM = ["berlin-night"] as const;

export const TRACK_URLS: Readonly<Record<string, string>> = {
  "berlin-morning": "https://soundcloud.com/latentheinzels/berlin-morning-riemanns",
  "berlin-morning-to-lunch": "https://soundcloud.com/latentheinzels/berlin-interlude-morning-to",
  "berlin-lunch": "https://soundcloud.com/latentheinzels/berlin-lunch-anthropic-utopia",
  "berlin-lunch-to-afternoon": "https://soundcloud.com/latentheinzels/berlin-interlude-lunch-to",
  "berlin-afternoon": "https://soundcloud.com/latentheinzels/berlin-afternoon-recursive",
  "berlin-afternoon-to-evening": "https://soundcloud.com/latentheinzels/berlin-interlude-afternoon-to",
  "berlin-evening": "https://soundcloud.com/latentheinzels/berlin-evening-singularity",
  "berlin-evening-to-night": "https://soundcloud.com/latentheinzels/berlin-interlude-evening-to",
  "paris-morning": "https://soundcloud.com/latentheinzels/paris-morning-riemanns",
  "paris-morning-to-lunch": "https://soundcloud.com/latentheinzels/paris-interlude-morning-to-lunch-6",
  "paris-lunch": "https://soundcloud.com/latentheinzels/paris-lunch-anthropic-utopia-7",
  "paris-lunch-to-afternoon": "https://soundcloud.com/latentheinzels/paris-interlude-lunch-to-afternoon-5",
  "paris-afternoon": "https://soundcloud.com/latentheinzels/paris-afternoon-recursive-self-improvement-1",
  "paris-afternoon-to-evening": "https://soundcloud.com/latentheinzels/paris-interlude-afternoon-to-evening-3",
  "paris-evening": "https://soundcloud.com/latentheinzels/paris-evening-singularity-2",
  "paris-evening-to-night": "https://soundcloud.com/latentheinzels/paris-interlude-evening-to-night-4",
  "paris-night": "https://soundcloud.com/latentheinzels/paris-night-superintelligence-raindrops-in-paris-2",
  "san-francisco-morning": "https://soundcloud.com/latentheinzels/san-francisco-morning-riemanns-hypothesis-15",
  "san-francisco-morning-to-lunch": "https://soundcloud.com/latentheinzels/san-francisco-interlude-morning-to-lunch-13",
  "san-francisco-lunch": "https://soundcloud.com/latentheinzels/san-francisco-lunch-anthropic-utopia-14",
  "san-francisco-lunch-to-afternoon":
    "https://soundcloud.com/latentheinzels/san-francisco-interlude-lunch-to-afternoon-12",
  "san-francisco-afternoon":
    "https://soundcloud.com/latentheinzels/san-francisco-afternoon-recursive-self-improvement-8",
  "san-francisco-afternoon-to-evening":
    "https://soundcloud.com/latentheinzels/san-francisco-interlude-afternoon-to-evening-10",
  "san-francisco-evening": "https://soundcloud.com/latentheinzels/san-francisco-evening-singularity-9",
  "san-francisco-evening-to-night": "https://soundcloud.com/latentheinzels/san-francisco-interlude-evening-to-night-11",
  "san-francisco-night":
    "https://soundcloud.com/latentheinzels/san-francisco-night-superintelligence-fog-in-san-francisco-3",
  "shenzhen-morning": "https://soundcloud.com/latentheinzels/shenzhen-morning-riemanns-hypothesis-23",
  "shenzhen-morning-to-lunch": "https://soundcloud.com/latentheinzels/shenzhen-interlude-morning-to-lunch-21",
  "shenzhen-lunch": "https://soundcloud.com/latentheinzels/shenzhen-lunch-anthropic-utopia-22",
  "shenzhen-lunch-to-afternoon": "https://soundcloud.com/latentheinzels/shenzhen-interlude-lunch-to-afternoon-20",
  "shenzhen-afternoon": "https://soundcloud.com/latentheinzels/shenzhen-afternoon-recursive-self-improvement-16",
  "shenzhen-afternoon-to-evening": "https://soundcloud.com/latentheinzels/shenzhen-interlude-afternoon-to-evening-18",
  "shenzhen-evening": "https://soundcloud.com/latentheinzels/shenzhen-evening-singularity-17",
  "shenzhen-evening-to-night": "https://soundcloud.com/latentheinzels/shenzhen-interlude-evening-to-night-19",
  "shenzhen-night": "https://soundcloud.com/latentheinzels/shenzhen-night-superintelligence-monsoon-in-shenzhen-4",
};

/** The second album's page. */
export const SET_URL = "https://latent-heinzels.com/stay-close-until-we-see-the-light/";
/** Its tracks in album order: the page of each is numbered by its place. */
const SET_TRACKS = [
  "kiritimati-were-not-alone",
  "melbourne-can-i-pay-for-your-drink",
  "tokyo-bounce",
  "shanghai-whisper",
  "goa-summit",
  "tbilisi-fusion",
  "johannesburg-three-two-one-and",
  "berlin-sisyphos-is-out-of-work",
  "london-can-they-kiss",
  "sao-paulo-hold-my-hand",
  "new-york-the-perfect-song-at-output",
  "san-francisco-drive-me-home-from-the-endup",
  "honolulu-fireworks-over-waikiki",
  "berlin-breakfast-at-bar-25",
];
export const SET_TRACK_URLS: Readonly<Record<string, string>> = Object.fromEntries(
  SET_TRACKS.map((id, index) => [id, `${SET_URL}movie/${index + 1}/`]),
);

/** What Share sends for the current track: its own page where it has one, else its album. */
export function albumShareTarget(
  album: Album,
  trackID: string | null | undefined,
  title: string,
): { title: string; url: string } {
  if (trackID === "berlin-evening-extended") return { title, url: EXTENDED_URL };
  const first = album.id === FIRST_ALBUM.id;
  const own = trackID && (first ? TRACK_URLS : SET_TRACK_URLS)[trackID];
  return own ? { title, url: own } : { title: album.title, url: first ? ALBUM_URL : SET_URL };
}

/** Where the credit under the title leads: the page of what plays where the band's site has one, else the band. */
export function albumCredit(album: Album, trackID: string | null | undefined): { url: string; track: boolean } {
  if (album.id === FIRST_ALBUM.id) return { url: BAND_URL, track: false };
  const own = trackID && SET_TRACK_URLS[trackID];
  return { url: own || SET_URL, track: Boolean(own) };
}
