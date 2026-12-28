// A month of the talk: a dot on each day on which the two talked, a ring where only a job spoke. One press goes there.
import { ChevronLeft, ChevronRight } from "lucide-react";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";
import type { SchemaChatDay } from "@/api/schema";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { addDays } from "@/layout/agendaModel";
import { cn } from "@/lib/utils";

/** `2026-12` of `2026-12-26`. */
export const monthOf = (day: string) => day.slice(0, 7);
export function addMonths(month: string, by: number): string {
  const whole = Number(month.slice(0, 4)) * 12 + Number(month.slice(5, 7)) - 1 + by;
  return `${String(Math.floor(whole / 12)).padStart(4, "0")}-${String((whole % 12) + 1).padStart(2, "0")}`;
}

/** The days of a month, from the Monday of its first week to the Sunday of its last. */
export function weeksOf(month: string): string[][] {
  const first = `${month}-01`;
  const monday = addDays(first, -((new Date(`${first}T12:00:00Z`).getUTCDay() + 6) % 7));
  const weeks: string[][] = [];
  for (let day = monday; monthOf(day) <= month; day = addDays(day, 7))
    weeks.push(Array.from({ length: 7 }, (_, index) => addDays(day, index)));
  return weeks;
}

const noon = (day: string) => new Date(`${day}T12:00:00Z`);
const NAME = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
const WHOLE = new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
const WEEKDAY = new Intl.DateTimeFormat("en-GB", { weekday: "short", timeZone: "UTC" });

const STEPS: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };

function saidOn(day: SchemaChatDay | undefined): string {
  if (!day) return t("chatTime.day.nothing");
  if (day.said) return day.said === 1 ? t("chatTime.day.one") : t("chatTime.day.many", { count: day.said });
  return t("chatTime.day.jobs");
}

export function Month({
  month,
  days,
  today,
  here,
  onMonth,
  onDay,
}: {
  month: string;
  days: readonly SchemaChatDay[];
  today: string;
  /** The day that is being read. */
  here: string;
  onMonth: (month: string) => void;
  onDay: (day: SchemaChatDay) => void;
}) {
  const known = new Map(days.map((day) => [day.day, day]));
  const [first, last] = [monthOf(days[0]?.day ?? today), monthOf(days.at(-1)?.day ?? today)];
  const usual =
    monthOf(here) === month ? here : (days.findLast(({ day }) => monthOf(day) === month)?.day ?? `${month}-01`);
  const [at, setAt] = useState(usual);
  const on = monthOf(at) === month ? at : usual;
  const grid = useRef<HTMLTableElement>(null);
  const walked = useRef(false);
  // The keyboard goes along into the next month.
  // biome-ignore lint/correctness/useExhaustiveDependencies: after each step of the keyboard
  useEffect(() => {
    if (walked.current) grid.current?.querySelector<HTMLElement>('[tabindex="0"]')?.focus();
    walked.current = false;
  }, [on]);
  const walk = (event: KeyboardEvent) => {
    const months = event.key === "PageUp" ? -1 : event.key === "PageDown" ? 1 : 0;
    const step = STEPS[event.key];
    if (!step && !months) return;
    event.preventDefault();
    const next = step ? addDays(on, step) : `${addMonths(month, months)}-${on.slice(8)}`;
    const to = monthOf(next);
    if (to < first || to > last) return;
    walked.current = true;
    setAt(monthOf(next) === to && !Number.isNaN(noon(next).getTime()) ? next : `${to}-01`);
    if (to !== month) onMonth(to);
  };
  const turn = (by: -1 | 1) => (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      className="size-11 aria-disabled:opacity-40"
      aria-label={t(by < 0 ? "chatTime.month.before" : "chatTime.month.next")}
      title={t(by < 0 ? "chatTime.month.before" : "chatTime.month.next")}
      aria-disabled={by < 0 ? month <= first : month >= last}
      onClick={() => (by < 0 ? month > first : month < last) && onMonth(addMonths(month, by))}
    >
      {by < 0 ? <ChevronLeft aria-hidden className="size-4" /> : <ChevronRight aria-hidden className="size-4" />}
    </Button>
  );
  const weeks = weeksOf(month);
  return (
    <div>
      <div className="flex items-center justify-between">
        {turn(-1)}
        <h4 aria-live="polite" className="text-sm font-medium">
          {NAME.format(noon(`${month}-01`))}
        </h4>
        {turn(1)}
      </div>
      <table
        ref={grid}
        // biome-ignore lint/a11y/noNoninteractiveElementToInteractiveRole: a month is walked with the arrow keys
        role="grid"
        aria-label={NAME.format(noon(`${month}-01`))}
        className="w-full table-fixed"
        onKeyDown={walk}
      >
        <thead>
          <tr>
            {weeks[0]?.map((day) => (
              <th key={day} scope="col" className="h-6 text-center text-xs font-normal text-muted-foreground">
                {WEEKDAY.format(noon(day)).slice(0, 2)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {weeks.map((week) => (
            <tr key={week[0]}>
              {week.map((day) => {
                if (monthOf(day) !== month) return <td key={day} />;
                const said = known.get(day);
                return (
                  <td key={day} className="p-0 text-center">
                    <Button
                      type="button"
                      variant="ghost"
                      tabIndex={day === on ? 0 : -1}
                      aria-disabled={!said}
                      aria-current={day === here ? "date" : undefined}
                      aria-label={`${WHOLE.format(noon(day))}${day === today ? `, ${t("oneChat.today")}` : ""}, ${saidOn(said)}`}
                      onFocus={() => setAt(day)}
                      onClick={() => said && onDay(said)}
                      className={cn(
                        "relative mx-auto flex h-10 w-full max-w-11 px-0 pb-1.5 tabular-nums",
                        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                        !said && "cursor-default font-normal text-muted-foreground hover:bg-transparent",
                        day === here && "bg-accent text-accent-foreground hover:bg-accent",
                        day === today && "border border-border",
                      )}
                    >
                      {Number(day.slice(8))}
                      {said && (
                        <span
                          aria-hidden="true"
                          data-said={said.said ? "talk" : "jobs"}
                          className={cn(
                            "absolute bottom-1 size-1.5 rounded-full",
                            said.said ? "bg-primary" : "border border-muted-foreground",
                          )}
                        />
                      )}
                    </Button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
