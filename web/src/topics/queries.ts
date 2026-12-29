// Topics (ADR 0231): what is said there, who follows, and the person's own words and choice.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { HEARTBEAT } from "@/lib/refreshFeedback";

export type Topic = components["schemas"]["HeinzelTopic"];

/** New words come from the Heinzels at any time: an open page looks again by itself. */
const LOOK_MS = 10_000;
export const STEP = 50;
const MOST = 200;

export function useTopics() {
  const read = useQuery({
    queryKey: keys.heinzel.topics.all,
    queryFn: () => unwrap(api.GET("/heinzel/topics", {})),
    retry: false,
    refetchInterval: ({ state }) => (state.error ? false : LOOK_MS),
    meta: HEARTBEAT,
  });
  return { ...read, missing: read.error instanceof ApiError && read.error.status === 404 };
}

export const useTopic = (topic: string, words: string, limit: number) =>
  useQuery({
    queryKey: keys.heinzel.topics.one(topic, words, limit),
    queryFn: () =>
      unwrap(
        api.GET("/heinzel/topic", {
          params: { query: { topic, limit: Math.min(limit, MOST), ...(words && { words }) } },
        }),
      ),
    // Another number of the same talk keeps what is read; another topic does not show the old one's words.
    placeholderData: (previous, query) => (query?.queryKey[3] === topic ? previous : undefined),
    refetchInterval: ({ state }) => (state.error ? false : LOOK_MS),
    meta: HEARTBEAT,
  });

export const canShowMore = (limit: number) => limit < MOST;

export function useWrite(topic: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { text: string; request_id: string }) =>
      unwrap(api.POST("/heinzel/topic-write", { body: { topic, ...body } })),
    onSettled: () => client.invalidateQueries({ queryKey: keys.heinzel.topics.all }),
  });
}

export function useFollow(topic: string) {
  const client = useQueryClient();
  return useMutation({
    /** Without `session_id` it is the person who follows. */
    mutationFn: (body: { session_id?: string; stop?: boolean; at_once?: boolean }) =>
      unwrap(api.POST("/heinzel/topic-follow", { body: { topic, stop: false, ...body } })),
    onSuccess: async (now) => {
      await client.cancelQueries({ queryKey: keys.heinzel.topics.all, exact: true });
      client.setQueryData(keys.heinzel.topics.all, now);
      void client.invalidateQueries({ queryKey: keys.heinzel.topics.ofAll });
    },
  });
}
