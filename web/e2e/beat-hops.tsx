// The sidebar's Swarm on the native album bridge, with a fictional host: its clock is the page's, so the test can
// compare each figure's hop with the position the host would report. Nothing is played or captured.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import type { SchemaConfigReport } from "../src/api/client";
import { AudioVisualizer } from "../src/audio/AudioVisualizer";
import { Sidebar } from "../src/layout/Sidebar";
import type { AlbumSnapshot } from "../src/sound/album";
import { selectAlbum } from "../src/sound/store";
import "../src/index.css";

const host = { playing: true, position: 20, at: performance.now(), trackID: "berlin-lunch" };
const positionAt = (now: number) => (host.playing ? host.position + (now - host.at) / 1000 : host.position);
const snapshot = (): AlbumSnapshot => ({
  active: true,
  phase: "ready",
  verified: 1,
  total: 1,
  verifiedBytes: 1,
  totalBytes: 1,
  error: null,
  title: "Fictional track",
  playing: host.playing,
  repeatMode: "Off",
  positionSeconds: positionAt(performance.now()),
  durationSeconds: 260,
  media: { albumID: "fixture", selectedTrackID: host.trackID, tracks: [], extendedVideo: null },
});
const report = () => window.dispatchEvent(new Event("heinzel-album-change"));
const move = (change: Partial<typeof host>) => {
  const now = performance.now();
  Object.assign(host, { position: positionAt(now), at: now }, change);
  report();
};
Object.assign(window, {
  heinzelDesktop: { album: async () => snapshot(), clientFlavor: "electron" },
  beatFixture: {
    positionAt,
    pause: () => move({ playing: false }),
    play: () => move({ playing: true }),
    seek: (seconds: number) => move({ position: seconds }),
    track: (trackID: string) => move({ trackID, position: 0 }),
  },
});
selectAlbum();

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
const client = new QueryClient({ defaultOptions: { queries: { enabled: false, retry: false } } });
const config: SchemaConfigReport = {
  files: [],
  can_reveal: false,
  file_manager: "Fixture",
  settings: [
    {
      section: "hz",
      key: "playful",
      value: true,
      default: true,
      source: "default",
      env: "HZ_PLAYFUL",
      description: "Fictional fixture setting",
    },
  ],
};
client.setQueryData(["system", "config", "show"], config);
createRoot(root).render(
  <QueryClientProvider client={client}>
    <MemoryRouter>
      <div className="flex h-dvh text-foreground">
        <aside aria-label="Main" className="h-full w-64 shrink-0 border-r border-border bg-sidebar">
          <Sidebar collapsed={false} onToggle={() => {}} onSearch={() => {}} onNotifications={() => {}} />
        </aside>
        <div className="min-w-0 flex-1 p-4">
          <h1>Beat fixture</h1>
        </div>
        <section aria-label="Audio visualizer" className="min-h-0 w-11 shrink-0 self-stretch border-l border-border">
          <AudioVisualizer />
        </section>
      </div>
    </MemoryRouter>
  </QueryClientProvider>,
);
