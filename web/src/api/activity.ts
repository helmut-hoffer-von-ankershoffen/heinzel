// `hz system doctor activity`: one window of the process activity report. Each window is its own cached query, so
// switching between 1 min, 5 min and 1 hour shows what was read before while the new one loads.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./client";
import { keys } from "./keys";
import type { components } from "./schema";

export type ActivityOverview = components["schemas"]["ActivityOverview"];
export type ActivityWindowSeconds = ActivityOverview["window"];
export const ACTIVITY_WINDOWS: readonly ActivityWindowSeconds[] = [60, 300, 3600];

export const useActivity = (window: ActivityWindowSeconds) =>
  useQuery({
    queryKey: keys.system.doctorActivity(window),
    queryFn: ({ signal }) => unwrap(api.GET("/system/doctor/activity", { params: { query: { window } }, signal })),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
    staleTime: 5_000,
  });
