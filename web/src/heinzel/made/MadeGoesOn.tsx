// What hz does for a page by itself, and what it may only do after the person's press (ADR 0238). It stands outside the
// frame of the page, in hz's own words: nothing a page draws can stand in its place.
import { Check, CircleStop, X } from "lucide-react";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { when } from "../page/when";
import { type Made, useAnswerMade, useMadeValue, useStopReadings } from "./queries";

export function MadeGoesOn({ made }: { made: Made }) {
  const answer = useAnswerMade(made);
  const stop = useStopReadings(made);
  const { asks, calls, goes_on, name, artifact, awake_until } = made;
  const { data } = useMadeValue(made);
  // What hz read once and never again: the page itself may leave out that it is from then.
  const once =
    artifact.shows.kind === "page" ? (artifact.shows.data ?? []).filter((each) => each.read && !each.read.every) : [];
  // What goes on only because the person wanted it on their devices ends with one press, and the widget stays there.
  const ends = artifact.shows.kind === "page" && (artifact.shows.data ?? []).some((each) => each.read?.there);
  const [from] = once
    .flatMap((each) => data?.data?.[each.name]?.as_of ?? [])
    .sort((a, b) => Date.parse(a) - Date.parse(b));
  return (
    <>
      {from && <p className="text-xs text-muted-foreground">{t("made.asOf", { when: when(from) ?? "" })}</p>}
      {goes_on && (
        <details className="text-xs text-muted-foreground wrap-anywhere">
          <summary className="cursor-pointer pointer-coarse:py-2">{t("made.goesOn", { what: goes_on })}</summary>
          {calls?.map((each) => (
            <p key={each} className="mt-1 whitespace-pre-line pl-4 font-mono">
              {each}
            </p>
          ))}
          {ends && (
            <PaneActions>
              <PaneAction icon={CircleStop} disabled={stop.isPending} onClick={() => stop.mutate()}>
                {t("made.stop")}
              </PaneAction>
            </PaneActions>
          )}
        </details>
      )}
      {awake_until && Date.parse(awake_until) > Date.now() && (
        <p className="text-xs text-muted-foreground">{t("made.awake", { until: when(awake_until) ?? "" })}</p>
      )}
      {asks && asks.length > 0 && (
        <section data-asks-you="" aria-label={t("made.asks", { name })} className="flex flex-col gap-1 text-sm">
          <hr className="mb-1 border-border" />
          <p>{t("made.asks", { name })}</p>
          <ul className="list-disc pl-5 wrap-anywhere">
            {asks.map((each) => (
              <li key={each} className="whitespace-pre-line">
                {each}
              </li>
            ))}
          </ul>
          <PaneActions>
            <PaneAction icon={Check} disabled={answer.isPending} onClick={() => answer.mutate(true)}>
              {t("made.yes")}
            </PaneAction>
            <PaneAction icon={X} disabled={answer.isPending} onClick={() => answer.mutate(false)}>
              {t("made.no")}
            </PaneAction>
          </PaneActions>
        </section>
      )}
    </>
  );
}
