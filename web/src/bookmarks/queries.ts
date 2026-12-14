// The bookmarks' data: `hz system bookmark` operations. The tree is owner data in hz, never in the browser's storage.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { api, type SchemaBookmarkList, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { compareCodeUnits } from "@/lib/sort";
import { movedList, type Place } from "./tree";

/** `hz system bookmark list`; read again now and then, since an agent or the CLI may add one. */
export const useBookmarks = () =>
  useQuery({
    queryKey: keys.system.bookmark.list,
    queryFn: () => unwrap(api.GET("/system/bookmark/list")),
    refetchInterval: 60_000,
    // A failed read shows no bookmarks; the next interval asks again, so there is no storm of retries.
    retry: false,
  });

const place = ({ parent, before }: Partial<Place>) => ({
  ...(parent ? { parent } : {}),
  ...(before ? { before } : {}),
});

export const bookmarkCalls = {
  add: (input: { url: string; title?: string } & Partial<Place>) =>
    unwrap(
      api.POST("/system/bookmark/add", {
        params: { query: { url: input.url, ...(input.title ? { title: input.title } : {}), ...place(input) } },
      }),
    ),
  folder: (input: { title: string } & Partial<Place>) =>
    unwrap(api.POST("/system/bookmark/folder", { params: { query: { title: input.title, ...place(input) } } })),
  edit: (input: { entry: string; title?: string; url?: string }) =>
    unwrap(api.POST("/system/bookmark/edit", { params: { query: input } })),
  move: (input: { entry: string } & Place) =>
    unwrap(api.POST("/system/bookmark/move", { params: { query: { entry: input.entry, ...place(input) } } })),
  remove: (entry: string) => unwrap(api.POST("/system/bookmark/remove", { params: { query: { entry } } })),
  restore: (entry: string) => unwrap(api.POST("/system/bookmark/restore", { params: { query: { entry } } })),
  favicon: (input: { origin: string; image: string }) =>
    unwrap(api.POST("/system/bookmark/favicon", { params: { query: input } })),
  fetchFavicons: () => unwrap(api.POST("/system/bookmark/fetch-favicons")),
};

/** Origins already handed to hz in this page: each is asked once, whether hz found an icon or not. */
const asked = new Set<string>();
/** hz asks this many sites per call, the first in order; the answer re-renders and the next call takes the rest. */
const FETCH_PER_CALL = 6;

/**
 * hz fetches the icons of bookmarked sites that have none yet from each site itself (never a favicon service, never a
 * request from this browser); the navigation shows a globe meanwhile and for sites without one.
 */
export function useFetchMissingFavicons(list: SchemaBookmarkList | undefined) {
  const fetchIcons = useIconCall(bookmarkCalls.fetchFavicons);
  const { mutate } = fetchIcons;
  const missing = (list?.bookmarks ?? [])
    .map((entry) => entry.origin)
    .filter(
      (origin): origin is string =>
        Boolean(origin) && !list?.favicons?.[origin as string] && !asked.has(origin as string),
    );
  const key = [...new Set(missing)].sort(compareCodeUnits).join(" ");
  useEffect(() => {
    if (!key) return;
    for (const origin of key.split(" ").slice(0, FETCH_PER_CALL)) asked.add(origin);
    mutate(undefined);
  }, [key, mutate]);
}

/** Tests start each case with a page that asked nothing yet. */
export function forgetAskedFavicons() {
  asked.clear();
}

/** Run one bookmark call; its answer is the whole new tree, shown at once everywhere. */
export function useBookmarkCall<Input>(call: (input: Input) => Promise<SchemaBookmarkList>) {
  const client = useQueryClient();
  return useMutation({ mutationFn: call, onSuccess: (list) => client.setQueryData(keys.system.bookmark.list, list) });
}

/**
 * Run one icon call: only its icons are taken. hz reads the tree for the answer after fetching the sites, so a move or
 * an add answered meanwhile can arrive first; taking the answer's whole tree would undo it on screen.
 */
export function useIconCall<Input>(call: (input: Input) => Promise<SchemaBookmarkList>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: call,
    onSuccess: (answer) =>
      client.setQueryData<SchemaBookmarkList>(keys.system.bookmark.list, (shown) =>
        shown ? { ...shown, favicons: { ...shown.favicons, ...answer.favicons } } : answer,
      ),
  });
}

/**
 * A move shown at once, before hz has answered: the cached tree changes first, hz's answer replaces it, and a failed
 * move puts the earlier tree back. Used where a person drags or steps an entry in the navigation.
 */
export function useOptimisticMove() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: bookmarkCalls.move,
    onMutate: async (input: { entry: string } & Place) => {
      await client.cancelQueries({ queryKey: keys.system.bookmark.list });
      const before = client.getQueryData<SchemaBookmarkList>(keys.system.bookmark.list);
      if (before) client.setQueryData(keys.system.bookmark.list, movedList(before, input.entry, input));
      return { before };
    },
    onError: (_error, _input, context) => {
      if (context?.before) client.setQueryData(keys.system.bookmark.list, context.before);
    },
    onSuccess: (list) => client.setQueryData(keys.system.bookmark.list, list),
  });
}
