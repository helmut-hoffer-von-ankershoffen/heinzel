import { BarChart3, CircleDot, Sparkles, Users } from "lucide-react";
import { setMaster, setStyle, useVizSettings, type VizStyle } from "./viz/settings";

const ROWS = [
  {
    style: "spectrum",
    label: "Spectrum",
    help: "Bars in the right rail that rise and glow with the music.",
    Icon: BarChart3,
  },
  { style: "aurora", label: "Aurora", help: "Soft ribbons of light under the whole window.", Icon: Sparkles },
  {
    style: "halo",
    label: "Halo",
    help: "A ring of rays around one Heinzel above the player, growing with each band.",
    Icon: CircleDot,
  },
  {
    style: "swarm",
    label: "Swarm",
    help: "Three Heinzels above the player jump, sway and nod with the music.",
    Icon: Users,
  },
] as const satisfies readonly { style: VizStyle; label: string; help: string; Icon: typeof BarChart3 }[];

/** What the visualizer listens to, and what each source needs from the person first. */
const LISTENS = [
  { what: "Heinzel's own sound", when: "Shown without asking: it is analysed in this page and never leaves it." },
  {
    what: "Microphone or shared audio",
    when: "Only after you choose it in the Audio pane and your browser asks you. Choose Off there to stop at once.",
  },
  {
    what: "System audio",
    when: "In supported Heinzel apps, choose Use system audio in the Audio pane and allow it. The Mac app remembers it and listens again when it starts; Off stops it.",
  },
] as const;

/** Settings > Appearance: the master switch and one switch per style, all on by default and applied at once. */
export function VisualizationSettings() {
  const settings = useVizSettings();
  return (
    <section aria-labelledby="audio-viz-settings">
      <h3 id="audio-viz-settings" className="mb-1 text-ui font-medium">
        Audio visualisation
      </h3>
      <p className="mb-2 text-sm text-muted-foreground">
        Choose an audio source in the Audio pane to visualize music from an embedded player. Nothing is recorded or
        uploaded.
      </p>
      {/* What is listened to and who said yes: the consent in one place, beside the switches it governs. */}
      <dl className="mb-2 grid gap-x-3 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
        {LISTENS.map(({ what, when }) => (
          <div key={what} className="contents">
            <dt className="font-medium">{what}</dt>
            <dd className="m-0 text-muted-foreground max-sm:mb-1">{when}</dd>
          </div>
        ))}
      </dl>
      <label className="flex min-h-9 items-center gap-2 text-sm">
        <input type="checkbox" checked={settings.master} onChange={(event) => setMaster(event.target.checked)} />
        Audio visualisation
      </label>
      {/* With the master switch off no style can be chosen, so none is shown (never a greyed-out list). */}
      {settings.master && (
        <div className="ml-6 border-l border-border/70 pl-3">
          {ROWS.map(({ style, label, help, Icon }) => (
            <label key={style} className="flex min-h-9 items-start gap-2 py-1 text-sm">
              <input
                type="checkbox"
                className="mt-1"
                checked={settings.styles[style]}
                onChange={(event) => setStyle(style, event.target.checked)}
              />
              <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
              <span>
                {label}
                <span className="block text-xs text-muted-foreground">{help}</span>
              </span>
            </label>
          ))}
        </div>
      )}
    </section>
  );
}
