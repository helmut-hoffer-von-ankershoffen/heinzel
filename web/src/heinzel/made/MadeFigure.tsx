// What a widget of a Heinzel shows, large on Today and small in the top bar. hz draws it itself; no code of the Heinzel
// runs here.
import { useNow, WidgetBody } from "@/components/Contributions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { useDrawn } from "./drawn";
import { MadePage } from "./MadePage";
import { type Made, type Size, useMadeValue } from "./queries";

type Widget = Parameters<typeof WidgetBody>[0]["widget"];

type Shows<Kind extends Made["artifact"]["shows"]["kind"]> = Extract<Made["artifact"]["shows"], { kind: Kind }>;

const FIGURE: Record<Size, string> = { small: "text-4xl", medium: "text-6xl", wide: "text-7xl" };

/** "5 d 14 h", "14 h 03 min", "03:12": the two parts that matter. */
export function left(until: string, now: Date): string {
  const seconds = Math.max(0, Math.round((new Date(until).getTime() - now.getTime()) / 1000));
  if (!seconds) return t("made.over");
  const [days, hours, minutes] = [
    Math.floor(seconds / 86_400),
    Math.floor(seconds / 3600) % 24,
    Math.floor(seconds / 60) % 60,
  ];
  if (days) return t("made.days", { days, hours });
  const two = (part: number) => String(part).padStart(2, "0");
  return hours ? t("made.hours", { hours, minutes: two(minutes) }) : `${two(minutes)}:${two(seconds % 60)}`;
}

function RandomFigure({ artifact, shows }: { artifact: Made["artifact"]; shows: Shows<"random"> }) {
  const { size } = artifact;
  const [value, again] = useDrawn(artifact.artifact_id, shows.low, shows.high, artifact.every);
  return (
    <Button
      variant="ghost"
      type="button"
      onClick={again}
      title={t("made.again")}
      aria-label={t("made.againFrom", { value })}
      className="-mx-1 inline-block h-auto w-fit max-w-full rounded-md px-1 text-left font-normal transition-transform hover:bg-accent/60 active:scale-95 motion-reduce:transition-none"
    >
      <span aria-live="polite" className={cn("font-semibold tabular-nums wrap-anywhere", FIGURE[size])}>
        {value}
      </span>
    </Button>
  );
}

function CountdownFigure({ until, size }: { until: string; size: Size }) {
  const now = useNow();
  return (
    <>
      <p role="timer" className={cn("font-semibold tabular-nums wrap-anywhere", FIGURE[size])}>
        {left(until, now)}
      </p>
      <p className="text-xs text-muted-foreground">
        {new Date(until).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}
      </p>
    </>
  );
}

/** The whole of it, with its title. */
export function MadeFigure({ made }: { made: Made }) {
  const { artifact } = made;
  const { shows, size } = artifact;
  if (shows.kind !== "random" && shows.kind !== "countdown") return <ReadFigure made={made} />;
  return (
    <>
      <h3 className="min-h-7 pr-10 text-xs text-muted-foreground wrap-anywhere">{artifact.title}</h3>
      {shows.kind === "random" ? (
        <RandomFigure artifact={artifact} shows={shows} />
      ) : (
        <CountdownFigure until={shows.until} size={size} />
      )}
    </>
  );
}

/** A value that hz reads, in the shape of every other card of Today. Words in it stay words: no button, no link. */
function ReadFigure({ made }: { made: Made }) {
  const { data, error, isPending } = useMadeValue(made);
  const problem = data?.problem || (error && !data ? t("made.unread") : "");
  if (made.artifact.shows.kind === "page" && !problem)
    return (
      <>
        <h3 className="min-h-7 pr-10 text-xs text-muted-foreground wrap-anywhere">{made.artifact.title}</h3>
        <MadePage key={made.saved_at} made={made} />
      </>
    );
  if (data?.widget && !problem)
    return (
      <div className="min-w-0 [&_[data-widget-head]]:pr-10">
        <WidgetBody widget={data.widget} run={() => {}} />
      </div>
    );
  return (
    <>
      <h3 className="min-h-7 pr-10 text-xs text-muted-foreground wrap-anywhere">{made.artifact.title}</h3>
      <p className="text-sm text-muted-foreground wrap-anywhere">{isPending ? t("state.loading") : problem}</p>
    </>
  );
}

/** The value alone, for the top bar. */
export function MadeValue({ made }: { made: Made }) {
  const { artifact } = made;
  const { shows } = artifact;
  if (shows.kind === "random") return <DrawnValue artifact={artifact} shows={shows} />;
  if (shows.kind === "countdown") return <LeftValue until={shows.until} />;
  return <ReadValue made={made} />;
}

function DrawnValue({ artifact, shows }: { artifact: Made["artifact"]; shows: Shows<"random"> }) {
  return useDrawn(artifact.artifact_id, shows.low, shows.high, artifact.every)[0];
}

function LeftValue({ until }: { until: string }) {
  return left(until, useNow());
}

function ReadValue({ made }: { made: Made }) {
  const { data } = useMadeValue(made);
  return (data?.widget && briefly(data.widget as Widget)) || made.artifact.title;
}

/** The one thing of a card that has room beside an icon. */
export function briefly(widget: Widget): string {
  if (widget.kind === "metric") return widget.value;
  if (widget.kind === "list") return widget.items[0]?.text ?? "";
  if (widget.kind === "chart") {
    const last = widget.series.at(-1)?.value;
    return last === null || last === undefined ? "" : `${last}${widget.unit ? ` ${widget.unit}` : ""}`;
  }
  return "";
}
