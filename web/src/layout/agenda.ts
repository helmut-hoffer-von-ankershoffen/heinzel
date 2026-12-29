// The bound calendar's agenda (`hz org agenda`), shared by the status bar and every screen that tells time in the
// calendar's zone. One query key, so the status bar and a conversation read it once and refresh it together.

import { useQuery } from "@tanstack/react-query";
import { afresh } from "@/api/afresh";
import { readDeadline } from "@/api/deadline";
import { readInTurn } from "@/api/readTurns";
import { ReadError } from "@/api/standing";
import { token } from "@/api/token";
import type { AgendaData } from "./calendarModel";

/** `GET /api/org/agenda`; answers 404 until the server has it, which shows as no meeting. */
export function useAgenda(enabled = true) {
  return useQuery({
    queryKey: ["org", "agenda"],
    enabled,
    queryFn: async ({ signal }): Promise<AgendaData> => {
      const request = new Request(new URL("/api/org/agenda", window.location.origin), {
        signal: readDeadline(signal),
        cache: "no-store",
        headers: { Authorization: `Bearer ${token() ?? ""}`, ...afresh() },
      });
      const response = await readInTurn(request);
      if (!response.ok) throw new ReadError(response.status, "Calendar unavailable");
      return (await response.json()) as AgendaData;
    },
    refetchInterval: 60_000,
    retry: false,
  });
}

/** The calendar's time zone, or undefined (the browser's) while there is no calendar. */
export function useCalendarZone(): string | undefined {
  return useAgenda().data?.timezone ?? undefined;
}
