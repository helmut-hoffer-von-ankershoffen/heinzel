// Mount the real app routes (Shell, sidebar, footer sound button and album player) with a synthetic native album host
// and locally answered API calls. Only the host boundary (`heinzelDesktop.album`) and the network are made up.
import { createRoot } from "react-dom/client";
import { createMemoryRouter, RouterProvider } from "react-router";
import { routes } from "../src/App";
import { Providers, queryClient } from "../src/app/providers";
import { ALBUMS } from "../src/sound/albums";
import { shell } from "../src/test/fixtures";
import "../src/index.css";

type Snapshot = Record<string, unknown> & { media: Record<string, unknown> & { selectedTrackID: string | null } };
const first = "dreaming-of-electric-snow";
const lists: Record<string, { id: string; title: string }[]> = {
  [first]: [
    { id: "berlin-morning", title: "Berlin Morning" },
    { id: "paris-afternoon-to-evening", title: "Paris Interlude: Afternoon to Evening Along the Seine" },
    { id: "paris-evening-to-night", title: "Paris Interlude: Evening to Night" },
  ],
  "stay-close-until-we-see-the-light": [
    { id: "kiritimati-were-not-alone", title: "We're Not Alone" },
    { id: "melbourne-can-i-pay-for-your-drink", title: "Can I Pay for Your Drink?" },
    { id: "berlin-breakfast-at-bar-25", title: "Breakfast at Bar 25" },
  ],
};
const state: Snapshot = {
  phase: "ready",
  verified: 3,
  total: 3,
  verifiedBytes: 800,
  totalBytes: 800,
  error: null,
  title: "Berlin Morning",
  active: true,
  playing: true,
  advancing: true,
  muted: false,
  volume: 0.8,
  effectiveGain: 0.8,
  repeatMode: "Album",
  positionSeconds: 42,
  durationSeconds: 180,
  media: { albumID: first, selectedTrackID: "berlin-morning", tracks: lists[first], extendedVideo: null },
};
const host = window as unknown as {
  albumCalls: unknown[];
  albumState: Snapshot;
  heinzelDesktop: unknown;
};
host.albumCalls = [];
(window as unknown as { shared: unknown[] }).shared = [];
host.albumState = state;
host.heinzelDesktop = {
  clientFlavor: "native",
  // `?ios=1`: the iPhone app's workspace view, as the hosted phone journey drives it.
  ...(new URLSearchParams(location.search).get("ios") === "1"
    ? { clientOS: "iOS", mobileWorkspace: true, albumRelease: true }
    : { clientOS: "macOS" }),
  // The host's share sheet: records what it was given.
  share: async (request: { title: string; url: string }) => {
    (window as unknown as { shared: unknown[] }).shared.push(request);
    return true;
  },
  albums: ALBUMS.map(({ id }) => id),
  album: async (action: string, options?: { albumID?: string; trackID?: string; seconds?: number; gain?: number }) => {
    host.albumCalls.push([action, options ?? null]);
    if (action === "play" && options?.albumID && options.albumID !== state.media.albumID) {
      const picked = lists[options.albumID] ?? [];
      Object.assign(state, { title: picked[0]?.title ?? "", positionSeconds: 0 });
      state.media = {
        ...state.media,
        albumID: options.albumID,
        selectedTrackID: picked[0]?.id ?? null,
        tracks: picked,
      };
    }
    const tracks = lists[String(state.media.albumID)] ?? [];
    if (action === "select" && options?.trackID) {
      const track = tracks.find((each) => each.id === options.trackID);
      Object.assign(state, { title: track?.title ?? "", positionSeconds: 0, playing: true, active: true });
      state.media = { ...state.media, selectedTrackID: options.trackID };
    }
    if (action === "next" || action === "previous") {
      const index = tracks.findIndex((each) => each.id === state.media.selectedTrackID);
      const track = tracks[(index + (action === "next" ? 1 : tracks.length - 1)) % tracks.length] ?? tracks[0];
      Object.assign(state, { title: track?.title ?? "", positionSeconds: 0 });
      state.media = { ...state.media, selectedTrackID: track?.id ?? null };
    }
    if (action === "play") Object.assign(state, { playing: true, active: true });
    if (action === "toggle") state.playing = !state.playing;
    if (action === "pausePlayback" || action === "releasePlayback")
      Object.assign(state, { playing: false, active: false });
    if (action === "volume" && typeof options?.gain === "number") state.volume = options.gain;
    return structuredClone(state);
  },
};

// The stream is the configured soundscape (the album plays over it), so picking it needs no page reload for its CSP.
const sound = {
  selected: "fm",
  effective: "fm",
  volume: 50,
  follow_theme: false,
  mute_in_meetings: false,
  duck_while_typing: false,
  signals: {},
  soundscapes: [
    {
      name: "off",
      title: "Off",
      kind: "off",
      module: null,
      plugin: null,
      selected: false,
      effective: false,
      fade_seconds: 0,
    },
    {
      name: "fm",
      title: "Example FM",
      kind: "stream",
      module: "system.sound",
      plugin: "heinzel",
      selected: true,
      effective: true,
      fade_seconds: 0,
      stream: {
        provider: "youtube",
        video: "aaaaaaaaaaa",
        frame_origin: "https://www.youtube-nocookie.com",
        embed_url: "https://www.youtube-nocookie.com/embed/aaaaaaaaaaa",
        watch_url: "https://www.youtube.com/watch?v=aaaaaaaaaaa",
      },
    },
  ],
};
// Picking a soundscape answers like `hz system sound use NAME`: the choice moves to it.
const use = (url: URL) => {
  const name = url.searchParams.get("name") ?? "off";
  sound.selected = name;
  sound.effective = name;
  for (const each of sound.soundscapes)
    Object.assign(each, { selected: each.name === name, effective: each.name === name });
  return sound;
};
const answers: Record<string, unknown> = { ...shell, "/api/system/sound/list": sound };
const realFetch = window.fetch.bind(window);
window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
  const request = new Request(input, init);
  const url = new URL(request.url);
  if (url.origin !== location.origin || !url.pathname.startsWith("/api/")) return realFetch(input, init);
  const answer = url.pathname.startsWith("/api/system/sound/use") ? use(url) : answers[url.pathname];
  return answer === undefined
    ? Response.json({ error: `no answer for ${url.pathname}` }, { status: 404 })
    : Response.json(answer);
};

sessionStorage.setItem("hz.token", "fixture-session");
localStorage.setItem("hz.sound.player", JSON.stringify({ docked: false, x: 420, y: 120, width: null }));
const router = createMemoryRouter(routes, { initialEntries: ["/"] });
const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <RouterProvider router={router} />
  </Providers>,
);
