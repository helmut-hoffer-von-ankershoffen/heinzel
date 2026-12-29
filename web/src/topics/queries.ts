// Topics (ADR 0231): what is said there, who follows, and the person's own words and choice.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { layOver, takeIn } from "@/api/overlay";
import type { components } from "@/api/schema";
import { usePress } from "@/heinzel/press";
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

type Topics = components["schemas"]["HeinzelTopics"];
/** Without `session_id` it is the person who follows. */
type Following = { session_id?: string; stop?: boolean; at_once?: boolean };

/** Who follows once hz has done this. */
function followed(one: Topic, { session_id: heinzel, stop = false, at_once }: Following, name: string): Topic {
  if (!heinzel) return { ...one, you_follow: !stop };
  const here = (each: Topic["followers"][number]) => each.heinzel === heinzel && !each.workspace;
  if (stop) return { ...one, followers: one.followers.filter((each) => !here(each)) };
  const now = one.followers.find(here) ?? { heinzel, name, workspace: "", workspace_name: "", alert: false };
  const next = at_once === undefined ? now : { ...now, at_once };
  const known = one.followers.some(here);
  return {
    ...one,
    followers: known ? one.followers.map((each) => (here(each) ? next : each)) : [...one.followers, next],
  };
}

/** As hz lists it, however it was typed. */
const same = (one: string, other: string) => one.toLocaleLowerCase() === other.toLocaleLowerCase();

export function useFollow(topic: string) {
  const client = useQueryClient();
  const all = keys.heinzel.topics.all;
  return usePress<Topics, Following>(topic, ({ session_id = "you", at_once }) => `${session_id} ${at_once}`, {
    send: (body) => unwrap(api.POST("/heinzel/topic-follow", { body: { topic, stop: false, ...body } })),
    shows: (what) => {
      const list = client.getQueryData<components["schemas"]["SessionList"]>(keys.heinzel.sessions);
      const name = list?.sessions?.find((one) => one.session_id === what.session_id)?.name ?? "";
      return layOver<Topics>(client, all, (now) => ({
        ...now,
        topics: now.topics.map((one) => (same(one.topic, topic) ? followed(one, what, name) : one)),
      }));
    },
    takes: async (now) => {
      await takeIn(client, all, now);
      void client.invalidateQueries({ queryKey: keys.heinzel.topics.ofAll });
    },
  });
}
