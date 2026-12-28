// The folders a Heinzel was given with the plus of its chat, each to look or to look and change, until they are taken
// back (ADR 0214).
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { layOver, takeIn } from "@/api/overlay";
import type { SchemaFolderGiven, SchemaFoldersGiven } from "@/api/schema";
import { tellOtherWindows } from "@/heinzel/changed";
import { usePress } from "@/heinzel/press";

const NONE: readonly SchemaFolderGiven[] = [];

function useList(sessionId: string) {
  return useQuery({
    queryKey: keys.heinzel.givenFolders(sessionId),
    queryFn: () => unwrap(api.GET("/heinzel/given-folders", { params: { query: { session_id: sessionId } } })),
    staleTime: 10_000,
    retry: false,
  });
}

/** The folders, in the order they were given; none where hz has no files in a chat. One with a `why` is closed now. */
export const useGivenFolders = (sessionId: string): readonly SchemaFolderGiven[] =>
  useList(sessionId).data?.folders ?? NONE;

/** What the computer is called they are on. */
export const useFolderMachine = (sessionId: string): string => useList(sessionId).data?.machine ?? "";

export type FolderChange =
  | { does: "give-folder"; path: string; change: boolean }
  | { does: "take-folder"; path: string };

/** Change what it may do in one, or take one back; hz answers with the whole list. */
export function useChangeFolders(sessionId: string) {
  const client = useQueryClient();
  const list = keys.heinzel.givenFolders(sessionId);
  return usePress<SchemaFoldersGiven, FolderChange>(sessionId, ({ path }) => `folder ${path}`, {
    send: ({ does, ...body }) =>
      does === "give-folder"
        ? unwrap(api.POST("/heinzel/give-folder", { body: { session_id: sessionId, change: false, ...body } }))
        : unwrap(api.POST("/heinzel/take-folder", { body: { session_id: sessionId, ...body } })),
    // One that is taken back goes once hz says so: the keyboard moves on with it.
    shows: (one) =>
      one.does === "give-folder"
        ? layOver<SchemaFoldersGiven>(client, list, (now) => ({
            ...now,
            folders: now.folders.map((each) => (each.path === one.path ? { ...each, change: one.change } : each)),
          }))
        : undefined,
    takes: async (now) => {
      await takeIn(client, list, now);
      tellOtherWindows([sessionId]);
    },
    refused: () => client.invalidateQueries({ queryKey: keys.heinzel.givenFolders(sessionId) }),
  });
}

/** Where a folder is, as people write it: `~` for the home folder. */
export const placeOf = (path: string): string => path.replace(/^\/(?:Users|home)\/[^/]+(?=\/|$)/, "~");
