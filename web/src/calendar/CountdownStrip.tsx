// The countdown, as one line above the cards: "Planning starts in 12:34", ticking; in the Mac app, while the countdown
// window is put away, with the button that brings it back. Mute and skip are the countdown's own switches.
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { spanText } from "@/layout/calendarModel";
import { type MeetingState, runAttention, useClock } from "./meetings";

type PanelDetail = { countdown?: { line?: string | null; away?: boolean } | null };

/** What the app says about its countdown window (`heinzel:panel { countdown }`): whether it is put away. */
export function useCountdownAway(): boolean {
  const [away, setAway] = useState(false);
  useEffect(() => {
    const listen = (event: Event) => {
      const detail = (event as CustomEvent<PanelDetail>).detail;
      if (detail && "countdown" in detail) setAway(Boolean(detail.countdown?.away));
    };
    window.addEventListener("heinzel:panel", listen);
    return () => window.removeEventListener("heinzel:panel", listen);
  }, []);
  return away;
}

const mmss = (seconds: number) =>
  `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;

export function CountdownStrip({ state }: { state: MeetingState }) {
  const { cards, acts } = state;
  const now = useClock(1000);
  const away = useCountdownAway();
  const target = cards?.countdown_target;
  if (!cards || target == null || !cards.first) return null;
  const left = target - Math.floor(now / 1000);
  const running = cards.first.kind === "now";
  let text: string;
  if (left > 0) {
    const leaving = running && Boolean(cards.countdown?.runs_until);
    text = t(leaving ? "calendar.strip.leaveIn" : running ? "calendar.strip.endsIn" : "calendar.strip.startsIn", {
      time: mmss(left),
    });
  } else if (running) text = t("calendar.strip.startedAgo", { span: spanText(Math.round(-left / 60)) });
  else return null;
  const countdown = cards.countdown;
  return (
    <div className="flex min-h-9 flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-border px-3 py-1 text-sm">
      <p className="font-medium tabular-nums">{text}</p>
      <div className="flex flex-wrap items-center gap-1">
        {away && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="pointer-coarse:min-h-11"
            onClick={() => runAttention("show")}
          >
            {t("calendar.strip.show")}
          </Button>
        )}
        {countdown && !state.offline && (
          <>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-pressed={countdown.muted}
              disabled={acts.busy}
              className="pointer-coarse:min-h-11"
              onClick={() => void acts.toggle("mute", !countdown.muted)}
            >
              {t(countdown.muted ? "calendar.card.unmute" : "calendar.card.mute")}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-pressed={countdown.skip}
              disabled={acts.busy}
              className="pointer-coarse:min-h-11"
              onClick={() => void acts.toggle("skip", !countdown.skip)}
            >
              {t(countdown.skip ? "calendar.card.unskip" : "calendar.card.skip")}
            </Button>
          </>
        )}
      </div>
    </div>
  );
}
