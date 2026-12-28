// What Heinzels suggest for the calendar (ADR 0248): nothing of it is in the calendar until its person takes it.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import type { Full } from "@/heinzel/jobs/types";
import { clock } from "@/layout/agendaModel";
import { HEARTBEAT } from "@/lib/refreshFeedback";

export type Suggestion = Full<components["schemas"]["CalendarSuggestions"]>["suggestions"][number];

const RESTING_MS = 30_000;

export const useSuggestions = (enabled = true) =>
  useQuery({
    queryKey: keys.heinzel.calendarSuggestions,
    queryFn: async () => (await unwrap(api.GET("/heinzel/calendar-suggestions"))).suggestions as Suggestion[],
    enabled,
    retry: false,
    refetchInterval: ({ state }) => (state.error ? false : RESTING_MS),
    meta: HEARTBEAT,
  });

/** "Take it" and "No": the answer holds what still waits, and a taken one is then an entry of the calendar. */
export function useAnswerSuggestion() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ one, take }: { one: Suggestion; take: boolean }) => {
      const body = { session_id: one.session_id, hand_id: one.hand_id, take };
      return (await unwrap(api.POST("/heinzel/calendar-suggestion-answer", { body }))).suggestions as Suggestion[];
    },
    onSuccess: async (left, { one, take }) => {
      await client.cancelQueries({ queryKey: keys.heinzel.calendarSuggestions });
      client.setQueryData(keys.heinzel.calendarSuggestions, left);
      if (take) void client.invalidateQueries({ queryKey: keys.org.everyWeek });
      void client.invalidateQueries({ queryKey: keys.heinzel.hands(one.session_id) });
      // An open chat learns from its messages that Undo stands below that answer now.
      if (take) void client.invalidateQueries({ queryKey: keys.heinzel.session(one.session_id) });
    },
    // Somebody may have answered it elsewhere, or the calendar has it and answered too late: what stands now is shown
    // before anything is pressed again.
    onError: () => {
      void client.invalidateQueries({ queryKey: keys.org.everyWeek });
      return client.invalidateQueries({ queryKey: keys.heinzel.calendarSuggestions });
    },
  });
}

/** The day a suggestion stands under, as `Day.key` names it. */
export function dayOf(one: Suggestion, tz: string | null): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: tz ?? undefined,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(one.start));
}

/** How many weeks after the week that begins on `monday` a suggestion's day is. */
export const weeksAhead = (day: string, monday: string) =>
  Math.floor((Date.parse(day) - Date.parse(monday)) / (7 * 24 * 3_600_000));

export const from = (one: Suggestion, tz: string | null) => clock(one.start, tz);
export const until = (one: Suggestion, tz: string | null) => clock(one.end, tz);
