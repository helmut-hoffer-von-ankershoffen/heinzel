// A share bar a module describes as data (GraphicWidget.shares): one full-width stacked bar of how a whole divides,
// and a legend with a swatch, the whole label (shortened only when its row runs out of room, see FittedName), what
// kind of part it is and the percent. Parts take the five series colours in order; a part that folds the rest ("3 others") and any sixth part are neutral. The bar is an image whose
// `summary` is its name, and every part has its words in the legend, so colour never carries meaning alone.
import type { components } from "@/api/schema";
import { FittedName } from "@/components/FittedName";
import { cn } from "@/lib/utils";

export type ShareData = components["schemas"]["ShareBar"];
type Segment = ShareData["segments"][number];

const SERIES = ["bg-series-1", "bg-series-2", "bg-series-3", "bg-series-4", "bg-series-5"] as const;
const REST = "bg-muted-foreground/45";

/** The fill of the part at `index`: a series colour, or neutral for the folded rest and any part beyond five. */
export function fillOf(segment: Segment, index: number): string {
  return /\d+ others$/.test(segment.label) ? REST : (SERIES[index] ?? REST);
}

export const percentOf = (share: number) => (share > 0 && share < 0.005 ? "<1%" : `${Math.round(share * 100)}%`);

export function ShareBar({ shares }: Readonly<{ shares: ShareData }>) {
  return (
    <div data-share-bar="" className="flex min-w-0 flex-col gap-2">
      <div
        role="img"
        aria-label={shares.summary}
        title={shares.summary}
        className="flex h-3.5 gap-0.5 overflow-hidden rounded"
      >
        {shares.segments.map((segment, index) => (
          <span
            key={segment.label}
            data-share-segment=""
            className={cn("h-full min-w-[3px]", fillOf(segment, index))}
            style={{ flex: `${segment.share} 1 0` }}
          />
        ))}
      </div>
      {/* The name takes all the room its row has: beside the kind and the percent where the legend is wide, with
          the kind on a line of its own where it is narrow (a phone). Only a name that still doesn't fit is shortened. */}
      <ul className="@container/legend grid gap-1.5 text-sm">
        {shares.segments.map((segment, index) => (
          <li
            key={segment.label}
            title={[segment.label, segment.detail, percentOf(segment.share)].filter(Boolean).join(" · ")}
            data-share-legend=""
            className="flex min-w-0 items-start gap-2"
          >
            <i aria-hidden="true" className={cn("mt-1 size-3 flex-none rounded-sm", fillOf(segment, index))} />
            <span className="flex min-w-0 flex-1 flex-col @sm/legend:flex-row @sm/legend:items-baseline @sm/legend:gap-2">
              <FittedName text={segment.label} className="@sm/legend:flex-1 @sm/legend:basis-0" />
              {segment.detail && (
                <span className="min-w-0 truncate text-xs text-muted-foreground @sm/legend:max-w-[40%] @sm/legend:flex-none">
                  {segment.detail}
                </span>
              )}
            </span>
            <span className="flex-none font-semibold tabular-nums">{percentOf(segment.share)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
