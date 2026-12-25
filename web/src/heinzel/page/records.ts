// Which of a Heinzel's older records hold something, so that its page shows only those. An entry holds something when a
// record is kept, a suggestion waits, a request of this tab is unfinished, or a connected service offers a read. A read
// that fails counts as held: the entry then says itself that it can't be read, and no record is lost from sight.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";
import { api, authorityMiddleware } from "@/api/client";
import { keys } from "@/api/keys";
import { authorityEpoch, subscribeAuthority } from "@/api/token";

export type RecordEntry = "terms" | "files" | "notices" | "sources" | "skills" | "turns" | "releases";

type Answer<T> = Promise<{ data?: T; response: Response }>;

async function holds<T>(call: Answer<T>, held: (data: T) => boolean): Promise<boolean> {
  try {
    const { data, response } = await call;
    return !response.ok || data === undefined || held(data);
  } catch {
    return true;
  }
}

/** Something this tab began for the Heinzel and has not finished. */
function unfinished(sessionId: string, start: string): boolean {
  try {
    return Object.keys(sessionStorage).some((key) => key.startsWith(start) && key.includes(sessionId));
  } catch {
    return false;
  }
}

function reads(sessionId: string, authority: number): Record<RecordEntry, () => Promise<boolean>[]> {
  const params = { query: { session_id: sessionId } };
  const one = { query: { session_id: sessionId, cursor: 0, limit: 1 } };
  let asked: Promise<boolean> | undefined;
  const terms = () => {
    asked ??= holds(api.GET("/heinzel/latest-scheduled-agent-proposal", { params }), (data) => data !== null);
    return asked;
  };
  return {
    terms: () => [Promise.resolve(unfinished(sessionId, "hz.agent-proposal.")), terms()],
    files: () => [holds(api.GET("/heinzel/personal-artifacts", { params }), (data) => !!data.artifacts?.length)],
    notices: () => [
      holds(api.GET("/heinzel/notification-proposals", { params: one }), (data) => data.items.length > 0),
    ],
    sources: () => [
      Promise.resolve(unfinished(sessionId, "hz.connected-")),
      holds(api.GET("/heinzel/connected-read-options", { params }), (data) => data.length > 0),
      holds(api.GET("/heinzel/connected-read-state", { params }), (data) => data.status !== "none"),
      holds(api.GET("/heinzel/latest-source-suggestion-view", { params }), (data) => data !== null),
      holds(api.GET("/heinzel/connected-read-set-proposal", { params }), (data) => data !== null),
      holds(api.GET("/heinzel/latest-source-set-suggestion-view", { params }), (data) => data !== null),
    ],
    skills: () => [
      Promise.resolve(unfinished(sessionId, "hz.skill-draft.")),
      holds(api.GET("/heinzel/skill-drafts", { params: one }), (data) => data.items.length > 0),
    ],
    turns: () => [
      Promise.resolve(unfinished(sessionId, "hz.agent-schedule.")),
      terms(),
      holds(api.GET("/heinzel/agent-schedules", { params: one }), (data) => data.items.length > 0),
      holds(api.GET("/heinzel/latest-schedule-suggestion-view", { params }), (data) => data !== null),
    ],
    releases: () => [
      holds(
        api.GET("/heinzel/release-draft-activity", { params, middleware: authorityMiddleware(authority) }),
        (data) => data.length > 0,
      ),
    ],
  };
}

/** The entries that hold something; empty until hz has answered. One that was shown stays while the page is open. */
export function useRecords(sessionId: string, wanted: readonly RecordEntry[]): readonly RecordEntry[] {
  const client = useQueryClient();
  const authority = useSyncExternalStore(subscribeAuthority, authorityEpoch);
  const { data } = useQuery({
    queryKey: keys.heinzel.records.at(sessionId, authority),
    queryFn: async () => {
      const shown = client.getQueryData<RecordEntry[]>(keys.heinzel.records.at(sessionId, authority)) ?? [];
      const all = reads(sessionId, authority);
      const held = await Promise.all(
        wanted.map(async (entry) => shown.includes(entry) || (await Promise.all(all[entry]())).includes(true)),
      );
      return wanted.filter((_, index) => held[index]);
    },
    retry: false,
  });
  return data ?? [];
}
