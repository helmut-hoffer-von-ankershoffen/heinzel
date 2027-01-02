// What a widget of a Heinzel shows, large on Today and small in the top bar. hz draws it itself; no code of the Heinzel
// runs here.
import { useNow, WidgetBody } from "@/components/Contributions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { useDrawn } from "./drawn";
import { left } from "./left";
import { MadePage } from "./MadePage";
import { NativeAlone } from "./NativeLook";
import { type Made, madeId, type Size, useMadeValue } from "./queries";

type Widget = Parameters<typeof WidgetBody>[0]["widget"];

type Shows<Kind extends Made["artifact"]["shows"]["kind"]> = Extract<Made["artifact"]["shows"], { kind: Kind }>;

const FIGURE: Record<Size, string> = { small: "text-4xl", medium: "text-6xl", wide: "text-7xl" };

function RandomFigure({ made, shows }: { made: Made; shows: Shows<"random"> }) {
  const { artifact } = made;
  const { size } = artifact;
  const [value, again] = useDrawn(madeId(made), shows.low, shows.high, made.artifact.every);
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
        <RandomFigure made={made} shows={shows} />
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
  const { artifact } = made;
  const { shows } = artifact;
  if (shows.kind === "page" && !shows.html && !shows.script) return <NativeAlone made={made} />;
  if (shows.kind === "page" && !problem)
    return (
      <>
        <h3 className="min-h-7 pr-10 text-xs text-muted-foreground wrap-anywhere">{made.artifact.title}</h3>
        <MadePage key={JSON.stringify([made.session_id, artifact.artifact_id, made.saved_at])} made={made} />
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
  if (shows.kind === "random") return <DrawnValue made={made} shows={shows} />;
  if (shows.kind === "countdown") return <LeftValue until={shows.until} />;
  return <ReadValue made={made} />;
}

function DrawnValue({ made, shows }: { made: Made; shows: Shows<"random"> }) {
  return useDrawn(madeId(made), shows.low, shows.high, made.artifact.every)[0];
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
