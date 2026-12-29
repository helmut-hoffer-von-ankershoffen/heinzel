// What a person put into the top bar: an icon and the value; a press shows the whole of it (ADR 0238).
import {
  AppWindow,
  BellRing,
  CalendarDays,
  ChartLine,
  Dices,
  FileText,
  Hash,
  Hourglass,
  List,
  type LucideIcon,
  NotebookText,
  PanelTopClose,
  ScrollText,
} from "lucide-react";
import { useRef, useState } from "react";
import { AnchoredPopover } from "@/components/AnchoredPopover";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { MadeBy } from "./MadeCards";
import { MadeFigure, MadeValue } from "./MadeFigure";
import { MadeGoesOn } from "./MadeGoesOn";
import { type Made, useChangeMade, useMadeAt, useTellTheApp } from "./queries";

const ICON: Record<Made["artifact"]["shows"]["kind"], LucideIcon> = {
  random: Dices,
  countdown: Hourglass,
  notes: NotebookText,
  dates: CalendarDays,
  report: ScrollText,
  file: FileText,
  value: Hash,
  list: List,
  line: ChartLine,
  page: AppWindow,
  waiting: BellRing,
};
/** More than these would push the title out of the bar; the rest stand on Today. */
const MOST = 3;

function BarItem({ made }: { made: Made }) {
  const anchor = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const change = useChangeMade(made);
  const { artifact } = made;
  const Icon = ICON[artifact.shows.kind];
  return (
    <div ref={anchor} className="min-w-0">
      <Button
        variant="ghost"
        aria-haspopup="dialog"
        aria-expanded={open}
        title={artifact.title}
        aria-label={artifact.title}
        onClick={() => setOpen(!open)}
        className="h-9 max-w-36 gap-1.5 px-2 text-sm font-medium tabular-nums pointer-coarse:h-11"
      >
        <Icon aria-hidden />
        <span className="truncate max-[479px]:hidden">
          <MadeValue made={made} />
        </span>
      </Button>
      {open && (
        <AnchoredPopover
          anchor={anchor}
          onClose={() => setOpen(false)}
          outsideCloses
          role="dialog"
          aria-label={artifact.title}
          className="w-72 max-w-[calc(100vw-1rem)] rounded-xl border border-border bg-popover p-3 text-sm text-foreground shadow-lg"
        >
          <MadeFigure made={made} />
          <MadeGoesOn made={made} />
          <MadeBy made={made} />
          <PaneActions>
            <PaneAction icon={PanelTopClose} onClick={() => change.mutate({ place: "today" })}>
              {t("made.notInBar")}
            </PaneAction>
          </PaneActions>
        </AnchoredPopover>
      )}
    </div>
  );
}

export function MadeInBar() {
  useTellTheApp(); // this one is there on every page
  return useMadeAt("top")
    .slice(0, MOST)
    .map((made) => <BarItem key={made.artifact.artifact_id} made={made} />);
}

/** The same ones in the window of the Mac's menu bar: there is room for the whole of each. */
export function MadeInMenuBar() {
  const made = useMadeAt("top");
  if (!made.length) return null;
  return (
    <ul aria-label={t("made.yours")} className="space-y-2">
      {made.map((each) => (
        <li key={each.artifact.artifact_id} className="rounded-lg bg-card p-3 text-sm">
          {/* This window shows no frame, so of a page with a script only its name stands here. */}
          {each.artifact.shows.kind === "page" ? each.artifact.title : <MadeFigure made={each} />}
        </li>
      ))}
    </ul>
  );
}
