// Several accepted meetings at one time: which one do you go to? The server decides whether it asks, the order with its
// reason, and what can be done about each one; this names them all, side by side in one card. It never picks one itself.
// Once chosen, the others are asked about one by one; after that a single quiet line stays, to change your mind.
import { Users } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { clock } from "@/layout/agendaModel";
import { spanText } from "@/layout/calendarModel";
import { cn } from "@/lib/utils";
import { Act, Draft, Status } from "./MeetingActs";
import {
  type Choice,
  httpsOnly,
  type MeetingState,
  type Overlap,
  type OverlapOption,
  openUrl,
  peopleText,
} from "./meetings";

const WHY = {
  organise: "calendar.overlap.why.organise",
  required: "calendar.overlap.why.required",
  smaller: "calendar.overlap.why.smaller",
} as const;
const ROLE = {
  organise: "calendar.overlap.role.organise",
  required: "calendar.overlap.role.required",
  optional: "calendar.overlap.role.optional",
} as const;

/** Whether something is still to be said about a meeting set aside. */
const unsettled = (option: OverlapOption) => option.aside && option.choices.some((choice) => choice.act === "leave");

export function OverlapCard({ overlap, state, small }: { overlap: Overlap; state: MeetingState; small: boolean }) {
  const [opened, setOpened] = useState(false);
  // The pressed button goes with its answer: the focus stays on the card, on its heading or its one line.
  const place = useRef<HTMLElement | null>(null);
  const pressed = useRef(false);
  const said = overlap.options.map((option) => `${option.id}${option.chosen}${unsettled(option)}`).join();
  // biome-ignore lint/correctness/useExhaustiveDependencies: moves only when what was said has changed
  useEffect(() => {
    if (pressed.current) place.current?.focus();
    pressed.current = false;
  }, [said]);
  const zone = state.cards?.timezone ?? null;
  const at = (epoch: number) => clock(epoch * 1000, zone);
  const { acts, offline } = state;
  const busyHere = overlap.options.some((option) => option.id === acts.on) && (acts.pending !== null || acts.busy);
  const chosen = overlap.options.filter((option) => option.chosen);
  const aside = overlap.options.filter((option) => option.aside);
  const together = overlap.options.some((option) => option.choices.some((choice) => choice.act === "choose"));
  const asks = overlap.ask !== null || aside.some(unsettled);
  const left = overlap.options.find((option) => option.leave_at);
  const names = (options: OverlapOption[]) => options.map((option) => option.title).join(", ");
  if (!asks && !opened && !busyHere)
    return (
      <p
        ref={(node) => {
          place.current = node;
        }}
        tabIndex={-1}
        data-overlap="quiet"
        className="flex flex-wrap items-center justify-between gap-x-2 text-sm text-muted-foreground"
      >
        <span className="min-w-0 break-words">
          {overlap.decided && aside.length > 0
            ? t("calendar.overlap.notGoing", { titles: names(aside) })
            : overlap.decided && left?.leave_at
              ? t("calendar.overlap.leavesTitle", { title: left.title, time: at(left.leave_at) })
              : t(overlap.kind === "same" ? "calendar.overlap.several" : "calendar.overlap.severalPartly", {
                  count: overlap.options.length,
                  time: at(overlap.start),
                })}
        </span>
        {!offline && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="pointer-coarse:min-h-11"
            onClick={() => setOpened(true)}
          >
            {t(overlap.decided ? "calendar.overlap.change" : together ? "calendar.overlap.open" : "calendar.card.show")}
          </Button>
        )}
      </p>
    );
  const heading =
    overlap.decided && chosen.length > 0
      ? t("calendar.overlap.goingTo", { titles: names(chosen) })
      : t(
          !together ? "calendar.overlap.whichPartly" : left ? "calendar.overlap.whichLater" : "calendar.overlap.which",
          {
            time: at(overlap.start),
          },
        );
  const press = (option: OverlapOption) => (choice: Choice) => {
    const link = httpsOnly(option.join ?? null);
    if (choice.act === "join" && link) openUrl(link);
    pressed.current = true;
    void acts.runOn(
      choice,
      { id: option.id, rev: option.rev },
      overlap.start,
      choice.act === "late" ? (option.late ?? 5) : undefined,
    );
  };
  return (
    <section
      aria-label={heading}
      data-overlap={overlap.decided ? "decided" : "open"}
      className="space-y-2 rounded-xl border border-foreground bg-card p-3 text-sm"
    >
      <h3
        ref={(node) => {
          place.current = node;
        }}
        tabIndex={-1}
        className="text-[17px] font-semibold break-words"
      >
        {heading}
      </h3>
      {overlap.decided && aside.some(unsettled) && (
        <p className="text-muted-foreground">{t("calendar.overlap.others")}</p>
      )}
      <ul className="grid gap-2 sm:grid-cols-[repeat(auto-fit,minmax(min(15rem,100%),1fr))]">
        {overlap.options.map((option) => (
          <li
            key={option.id}
            data-option={option.chosen ? "chosen" : option.aside ? "aside" : "open"}
            className={cn(
              "flex min-w-0 flex-col gap-1.5 rounded-lg border p-2.5",
              option.chosen ? "border-foreground bg-muted" : "border-border",
            )}
          >
            <p className={cn("font-semibold break-words", option.aside && "font-medium text-muted-foreground")}>
              {option.title}
            </p>
            <p className="text-muted-foreground">
              {at(option.start)} – {at(option.end)}
              {option.where ? ` · ${option.where}` : ""}
            </p>
            <p className="flex flex-wrap items-center gap-x-1.5 text-muted-foreground">
              {option.role && <span>{t(ROLE[option.role])} ·</span>}
              {(option.people ?? 0) > 0 && (
                <span className="inline-flex items-center gap-1">
                  <Users className="size-3.5" aria-hidden="true" />
                  {peopleText(option.people ?? 0)} ·
                </span>
              )}
              {(option.minutes ?? 0) > 0 && (
                <span>{t("calendar.overlap.minutes", { span: spanText(option.minutes ?? 0) })}</span>
              )}
            </p>
            {option.leave_at && (
              <p>
                {t(overlap.decided ? "calendar.overlap.leaves" : "calendar.overlap.leavesOr", {
                  time: at(option.leave_at),
                  end: at(option.end),
                })}
              </p>
            )}
            {option.chosen && <p className="font-medium">{t("calendar.overlap.chosen")}</p>}
            {option.aside && <p className="font-medium">{t("calendar.overlap.aside")}</p>}
            {!overlap.decided && option.why && <p className="font-medium">{t(WHY[option.why])}</p>}
            {!offline && option.choices.length > 0 && !(acts.on === option.id && acts.pending) && (
              <div className="mt-auto flex flex-wrap gap-2 pt-1" data-overlap-acts="">
                {option.choices.map((choice) => (
                  <Act
                    key={choice.word}
                    choice={choice}
                    state={state}
                    small={small}
                    tight={false}
                    press={press(option)}
                    about={option.title}
                  />
                ))}
              </div>
            )}
            {acts.on === option.id && <Draft state={state} title={option.title} />}
            {acts.on === option.id && <Status state={state} quiet />}
          </li>
        ))}
      </ul>
      {opened && !asks && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="pointer-coarse:min-h-11"
          onClick={() => setOpened(false)}
        >
          {t("calendar.card.hide")}
        </Button>
      )}
    </section>
  );
}
