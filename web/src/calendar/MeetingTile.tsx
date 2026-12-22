// The first tile of Today: the next or running meeting in its compact form. It is left out while there is nothing to
// say (no calendar, no meeting, and every calendar could be read) and while the calendar sidebar is open, so the same meeting is not on screen twice.
// Its page is the calendar beside Today: the Open button in the corner opens it, as on every card with a page.
import { ArrowUpRight } from "lucide-react";
import { PaneAction, PaneChrome } from "@/components/PaneActions";
import { t } from "@/i18n";
import { MeetingCards } from "./MeetingCards";
import { useMeetings } from "./meetings";

export function MeetingTile({ onOpen }: { onOpen?: () => void }) {
  const cards = useMeetings();
  if (
    !cards.data ||
    cards.data.problem ||
    !(cards.data.first || cards.data.asked || cards.data.overlap || cards.data.unread)
  )
    return null;
  return (
    <li
      data-widget="meeting-tile"
      className="relative flex min-w-0 flex-col gap-2 rounded-lg border-l-4 border-l-border bg-card p-1 text-sm shadow-sm"
    >
      {onOpen && (
        <PaneChrome>
          <PaneAction ghost icon={ArrowUpRight} data-widget-open="" onClick={onOpen}>
            {t("calendar.openCalendar")}
          </PaneAction>
        </PaneChrome>
      )}
      <div className={onOpen ? "pr-9 pointer-coarse:pr-12" : undefined}>
        <MeetingCards variant="tile" />
      </div>
    </li>
  );
}
