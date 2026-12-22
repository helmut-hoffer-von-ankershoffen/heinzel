// The row of a meeting: what may be done about it, exactly as the server decided it (`choices`): which acts, their
// order, the one filled button and what stands behind More. No rule of its own; the Mac window and the iPhone draw
// the same row.
import { Check, Clock, Ellipsis, Footprints, type LucideIcon, MapPin, Play, Video, VideoOff } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented";
import { t } from "@/i18n";
import { conferenceLink } from "@/lib/conferenceLink";
import { cn } from "@/lib/utils";
import { type Choice, httpsOnly, type MeetingCard, type MeetingState, MINUTES, openUrl, WORDS } from "./meetings";

/** Only the acts that move you carry an icon, so five buttons stay calm. */
const ICONS: Partial<Record<Choice["word"], LucideIcon>> = {
  join: Video,
  accept_join: Video,
  no_link: VideoOff,
  onmyway: Footprints,
  accept_onmyway: Footprints,
  start: Play,
  directions: MapPin,
  accept: Check,
};

/** The row to draw for `card` now; empty while offline or without a countdown to answer. */
export function rowOf(card: MeetingCard, state: MeetingState): Choice[] {
  return state.offline || !state.acts.canAct ? [] : card.choices;
}

/** Directions in the default maps: Apple's page opens its app on a Mac or iPhone and works in any browser. */
const directions = (place: string) => `https://maps.apple.com/?daddr=${encodeURIComponent(place)}&dirflg=d`;

export function MeetingActs({
  card,
  state,
  small = false,
  bar = false,
  barred = false,
}: {
  card: MeetingCard;
  state: MeetingState;
  small?: boolean;
  /** The phone's bar: the buttons alone, the card above shows the message and its outcome. */
  bar?: boolean;
  /** The phone's bar already shows this row: it is left out here on a phone. */
  barred?: boolean;
}) {
  const [more, setMore] = useState(false);
  const { acts } = state;
  const row = rowOf(card, state);
  const mine = acts.on === card.event.id;
  const behind = row.filter((choice) => choice.more);
  const press = (choice: Choice) => {
    const link = httpsOnly(conferenceLink(card.event.conference_url));
    if (choice.act === "join" && link) openUrl(link);
    if (choice.act === "directions") {
      if (card.event.location) openUrl(directions(card.event.location));
      return;
    }
    setMore(false);
    void acts.run(choice, card.event.id);
  };
  const tight = row.filter((choice) => !choice.more).length > 3;
  const draw = (choice: Choice) => (
    <Act key={choice.word} choice={choice} state={state} small={small} tight={tight} press={press} />
  );
  return (
    <>
      {state.cards?.countdown?.going && row.some((choice) => choice.act === "back") && !bar && (
        <p className="text-sm font-medium">{t("calendar.card.going")}</p>
      )}
      {row.length > 0 && !(mine && acts.pending && !bar) && (
        <div
          className={cn(
            "flex w-full flex-wrap items-center gap-2 max-sm:flex-nowrap max-sm:gap-1",
            barred && "max-sm:hidden",
          )}
          data-meeting-acts=""
        >
          {row.filter((choice) => !choice.more).map(draw)}
          {behind.length > 0 && (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              title={t("calendar.card.more")}
              aria-label={t("calendar.card.more")}
              aria-expanded={more}
              className={cn(small && "size-8", "max-sm:w-7 max-sm:shrink-0 pointer-coarse:h-11 sm:pointer-coarse:w-11")}
              onClick={() => setMore(!more)}
            >
              <Ellipsis aria-hidden="true" />
            </Button>
          )}
        </div>
      )}
      {more && row.length > 0 && !(mine && acts.pending && !bar) && (
        <div className={cn("flex w-full flex-wrap gap-2", barred && "max-sm:hidden")}>{behind.map(draw)}</div>
      )}
      {mine && !bar && <Draft state={state} title={card.event.title || t("calendar.noTitle")} />}
      {mine && !bar && <Status state={state} />}
    </>
  );
}

function Act({
  choice,
  state,
  small,
  tight,
  press,
}: {
  choice: Choice;
  state: MeetingState;
  small: boolean;
  /** Four buttons or more: on a phone they give up icons and padding, never a word, so More stays on their line. */
  tight: boolean;
  press: (choice: Choice) => void;
}) {
  const Icon = ICONS[choice.word];
  const text = t(WORDS[choice.word]);
  if (!choice.enabled)
    return (
      <span title={text} className="inline-flex items-center gap-1.5 px-1 text-[13px] text-muted-foreground">
        {Icon && <Icon className="size-4" aria-hidden="true" />}
        <span className="max-sm:sr-only">{text}</span>
      </span>
    );
  return (
    <Button
      type="button"
      variant={choice.primary ? "solid" : "outline"}
      size={small ? "sm" : "default"}
      className={cn(
        tight ? "max-sm:px-1 max-sm:text-[13px]" : "max-sm:px-2",
        "max-sm:min-w-0 max-sm:flex-auto",
        "pointer-coarse:min-h-11",
      )}
      disabled={state.acts.busy}
      onClick={() => press(choice)}
    >
      {/* On a phone only the camera keeps its icon, so the row and More stay on one line. */}
      {Icon && <Icon aria-hidden="true" className={cn((tight || Icon !== Video) && "max-sm:hidden")} />}
      {text}
    </Button>
  );
}

/** What the countdown drafted, shown before anything is sent; or the minutes of a longer meeting nobody is told of. */
function Draft({ state, title }: { state: MeetingState; title: string }) {
  const { acts } = state;
  const { pending } = acts;
  if (!pending) return null;
  const declines = pending.choice.act === "decline";
  const heading = !pending.draft
    ? t("calendar.card.extendBy")
    : declines
      ? t("calendar.card.draftDecline", { title })
      : t("calendar.card.draftLate", { to: pending.draft.to || "" });
  const commit = !pending.draft
    ? t("calendar.card.extendCommit")
    : t(declines ? "calendar.card.draftDeclineSend" : "calendar.card.draftSend");
  return (
    <fieldset aria-label={heading} className="min-w-0 space-y-2 rounded-lg border border-border p-2.5">
      <p className="font-medium break-words">{heading}</p>
      {pending.draft && (
        <p className="text-sm whitespace-pre-line break-words text-muted-foreground">{pending.draft.text}</p>
      )}
      {(pending.choice.act === "late" || pending.choice.act === "extend") && (
        <SegmentedControl
          legend={t("calendar.card.draftMinutes")}
          value={String(pending.minutes)}
          onSelect={(value) => void acts.rechoose(Number(value) as (typeof MINUTES)[number])}
          segments={MINUTES.map((minutes) => ({ value: String(minutes), label: String(minutes), icon: Clock }))}
        />
      )}
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="solid"
          className="pointer-coarse:min-h-11"
          disabled={acts.busy}
          onClick={() => void acts.approve()}
        >
          {commit}
        </Button>
        <Button
          type="button"
          variant="outline"
          className="pointer-coarse:min-h-11"
          disabled={acts.busy}
          onClick={acts.dismiss}
        >
          {t("calendar.card.notNow")}
        </Button>
      </div>
    </fieldset>
  );
}

function Status({ state }: { state: MeetingState }) {
  const { acts } = state;
  const text = acts.busy
    ? t("calendar.card.acting")
    : acts.problem === "changed"
      ? t("calendar.card.actChanged")
      : acts.problem === "failed"
        ? t("calendar.card.actFailed")
        : acts.sent
          ? t("calendar.card.actSent")
          : null;
  if (!text) return null;
  return (
    <p role="status" className={cn("text-sm", acts.problem ? "text-warn" : "text-muted-foreground")}>
      {text}
    </p>
  );
}
