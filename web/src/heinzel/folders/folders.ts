// The folders a Heinzel was given with the plus of its chat, each to look or to look and change, until they are taken
// back (ADR 0214).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaFolderGiven } from "@/api/schema";
import { tellOtherWindows } from "@/heinzel/changed";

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
  return useMutation({
    mutationFn: ({ does, ...body }: FolderChange) =>
      does === "give-folder"
        ? unwrap(api.POST("/heinzel/give-folder", { body: { session_id: sessionId, change: false, ...body } }))
        : unwrap(api.POST("/heinzel/take-folder", { body: { session_id: sessionId, ...body } })),
    onSuccess: (list) => {
      client.setQueryData(keys.heinzel.givenFolders(sessionId), list);
      tellOtherWindows([sessionId]);
    },
  });
}

/** Where a folder is, as people write it: `~` for the home folder. */
export const placeOf = (path: string): string => path.replace(/^\/(?:Users|home)\/[^/]+(?=\/|$)/, "~");
