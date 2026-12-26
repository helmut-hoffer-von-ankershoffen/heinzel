// The first tile of Today: the next or running meeting in its compact form. It is left out while there is nothing to
// say (no calendar, no meeting, and every calendar could be read) and while the calendar sidebar is open, so the same meeting is not on screen twice.
// Its page is the calendar beside Today: the Open button in the corner opens it, as on every card with a page.
import { ArrowUpRight } from "lucide-react";
import { PaneAction, PaneChrome } from "@/components/PaneActions";
import { t } from "@/i18n";
import { isExpiredSignIn, SignInProblem } from "@/layout/SignInProblem";
import { useSignedIn } from "@/layout/signedIn";
import { useFollows } from "@/lib/useFollows";
import { MeetingCards } from "./MeetingCards";
import { notConnected, useMeetings } from "./meetings";

/** The label of the first card, or the one line before it, as tall as the button beside it. */
const FIRST_LINE =
  "[&>[data-variant]>:first-child>p:first-child]:flex [&>[data-variant]>:first-child>p:first-child]:min-h-9 [&>[data-variant]>:first-child>p:first-child]:items-center [&>[data-variant]>:first-child>p:first-child]:pr-10 [&>[data-variant]>p:first-child]:min-h-9 [&>[data-variant]>p:first-child]:pr-10 pointer-coarse:[&>[data-variant]>:first-child>p:first-child]:pr-12 pointer-coarse:[&>[data-variant]>p:first-child]:pr-12";

function OpenCalendar({ onOpen }: { onOpen: () => void }) {
  return (
    <PaneChrome>
      <PaneAction ghost icon={ArrowUpRight} data-widget-open="" onClick={onOpen}>
        {t("calendar.openCalendar")}
      </PaneAction>
    </PaneChrome>
  );
}

/** A connected calendar that could not be read: an empty Today would say that there are no meetings. When a new sign-in
 * mends it, that is one press right here. */
function UnreadTile({ problem, onOpen }: { problem: string; onOpen?: () => void }) {
  return (
    <li
      ref={useFollows()}
      data-widget="meeting-tile"
      className="relative flex min-w-0 flex-col gap-2 self-start rounded-lg border-l-4 border-l-warn bg-card p-3 text-sm shadow-sm"
    >
      {onOpen && <OpenCalendar onOpen={onOpen} />}
      <h3 className="pr-10 font-semibold">{t("calendar.tile.unread")}</h3>
      {isExpiredSignIn(problem) ? (
        <SignInProblem problem={problem} />
      ) : (
        <p className="text-xs text-muted-foreground">{t("calendar.tile.unreadHint")}</p>
      )}
    </li>
  );
}

/** After a sign-in that worked, when the day has nothing to show: said for a moment where the card stood. */
function SignedInTile({ said }: { said: string }) {
  return (
    <li className="min-w-0 self-start rounded-lg border-l-4 border-l-ok bg-card p-3 text-sm shadow-sm">
      <p role="status" className="wrap-anywhere">
        {said}
      </p>
    </li>
  );
}

export function MeetingTile({ onOpen }: { onOpen?: () => void }) {
  const cards = useMeetings();
  const signedIn = useSignedIn();
  const follows = useFollows();
  // Nothing connected is nothing to show here: setup offers it.
  if (cards.data?.problem)
    return notConnected(cards.data.problem) ? null : <UnreadTile problem={cards.data.problem} onOpen={onOpen} />;
  if (!cards.data || !(cards.data.first || cards.data.asked || cards.data.overlap || cards.data.unread))
    return signedIn ? <SignedInTile said={signedIn} /> : null;
  return (
    <li
      ref={follows}
      data-widget="meeting-tile"
      // It is taller than most cards: they stack beside it instead of growing with it.
      className="relative row-span-2 flex min-w-0 flex-col gap-2 self-start rounded-lg border-l-4 border-l-border bg-card p-2 pt-1 text-sm shadow-sm"
    >
      {onOpen && <OpenCalendar onOpen={onOpen} />}
      {signedIn && (
        <p role="status" className="pt-1 pr-10 pl-1 text-xs wrap-anywhere text-muted-foreground">
          {signedIn}
        </p>
      )}
      {/* Only the first line leaves room for the button in the corner; the cards below take the whole width. */}
      <div className={onOpen ? FIRST_LINE : undefined}>
        <MeetingCards variant="tile" />
      </div>
    </li>
  );
}
