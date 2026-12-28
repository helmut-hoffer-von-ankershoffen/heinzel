// What the person wants of every Heinzel (ADR 0218): the text, what the Heinzels noted, and the files of other programs.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";

type Schemas = components["schemas"];
export type ProfileView = Schemas["ProfileView"];
export type KnownLine = Schemas["KnownLineView"];
export type FileOf = Schemas["FoundFile"]["of"];

export const useMyProfile = () =>
  useQuery({
    queryKey: keys.heinzel.person("text"),
    queryFn: () => unwrap(api.GET("/heinzel/person-profile")),
  });

export const useNoted = () =>
  useQuery({
    queryKey: keys.heinzel.person("noted"),
    queryFn: () => unwrap(api.GET("/heinzel/person-profile-lines")),
  });

export const useOtherFiles = () =>
  useQuery({
    queryKey: keys.heinzel.person("there"),
    queryFn: () => unwrap(api.GET("/heinzel/person-profile-found")),
  });

/** One change of the text: hz answers with how it stands then, also after it refused one that somebody was faster with. */
function useChange<Asked>(ask: (asked: Asked) => Promise<ProfileView>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ask,
    onSuccess: async (now) => {
      // A read that began before the press must not bring back what stood before it.
      await client.cancelQueries({ queryKey: keys.heinzel.person("text") });
      client.setQueryData(keys.heinzel.person("text"), now);
      await client.invalidateQueries({ queryKey: keys.heinzel.notes.all });
    },
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.person("text") }),
  });
}

export const useSaveProfile = () =>
  useChange((body: { text: string; version: string }) => unwrap(api.POST("/heinzel/person-profile-save", { body })));

export const useUndoProfile = () =>
  useChange((version: string) => unwrap(api.POST("/heinzel/person-profile-undo", { body: { version } })));

export function useMoveNoted() {
  const client = useQueryClient();
  const move = useChange((body: { lines: { heinzel: string; line: string }[]; version: string }) =>
    unwrap(api.POST("/heinzel/person-profile-move", { body })),
  );
  return {
    ...move,
    move: (lines: KnownLine[], version: string, done: () => void) =>
      move.mutate(
        { lines: lines.map(({ heinzel, line }) => ({ heinzel, line })), version },
        {
          onSuccess: done,
          onSettled: () => client.invalidateQueries({ queryKey: keys.heinzel.person("noted") }),
        },
      ),
  };
}

/** Reads the one file whose button was pressed; hz keeps nothing of it. */
export const useTakeFile = () =>
  useMutation({
    mutationFn: (of: FileOf) => unwrap(api.POST("/heinzel/person-profile-take", { body: { of } })),
    gcTime: 0,
  });
