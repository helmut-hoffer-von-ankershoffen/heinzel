// The notes the Heinzels and the person share (ADR 0218), and the files of their folder (ADR 0224).

import { keepPreviousData, type UseQueryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { tellOtherWindows } from "@/heinzel/changed";

type Schemas = components["schemas"];
export type Note = Schemas["Note"];
export type NoteRow = Schemas["NoteRow"];
export type NoteList = Schemas["NoteList"];
export type NoteLink = Schemas["NoteLink"];
export type NoteGraph = Schemas["NoteGraph"];
export type NoteFile = Schemas["NoteFile"];
export type FileToLink = Schemas["FileToLink"];
export type FileChange = Schemas["SpaceChange"];

export type Question = { words: string; tag: string; away: boolean; limit: number };

export const useNotes = ({ words, tag, away, limit }: Question) =>
  useQuery({
    queryKey: keys.heinzel.notes.list(words, tag, away, limit),
    queryFn: () =>
      unwrap(
        api.GET("/heinzel/notes", {
          // The page of a Heinzel is a note as well, but it is shown with that Heinzel.
          params: { query: { limit, away, kind: "Note", ...(words && { words }), ...(tag && { tag }) } },
        }),
      ),
    // While one searches, the last list stays. The trash and the notes never stand in for each other: what is pressed
    // there would delete a note that nobody threw away.
    placeholderData: (previous, query) => (query?.queryKey[5] === away ? previous : undefined),
  });

/** The notes and their links, for the picture: those with the most links when there are more than it holds. */
export const useNoteGraph = () =>
  useQuery({
    queryKey: keys.heinzel.notes.graph,
    queryFn: () => unwrap(api.GET("/heinzel/note-graph", { params: { query: { limit: 300 } } })),
  });

export const useNote = (note: string) =>
  useQuery({
    queryKey: keys.heinzel.notes.one(note),
    queryFn: () => unwrap(api.GET("/heinzel/note", { params: { query: { note } } })),
    retry: false,
  });

/** One change of a note or of the tags; whatever it was, every list may be different then. */
function useChange<Asked, Answer>(ask: (asked: Asked) => Promise<Answer>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ask,
    onSettled: () => {
      tellOtherWindows(); // the page of a Heinzel is a note, with its tags
      return client.invalidateQueries({ queryKey: keys.heinzel.notes.all });
    },
  });
}

export const useSaveNote = () =>
  useChange(
    (body: { text: string; title?: string; tags?: string[]; note?: string; version?: string; checked?: boolean }) =>
      unwrap(api.POST("/heinzel/note-save", { body: { note: "", title: "", version: "", checked: false, ...body } })),
  );
export const useDeleteNote = () =>
  useChange((note: string) => unwrap(api.POST("/heinzel/note-delete", { body: { note } })));
export const useBringBack = () =>
  useChange((note: string) => unwrap(api.POST("/heinzel/note-bring-back", { body: { note } })));
export const useUndoNote = () =>
  useChange((note: string) => unwrap(api.POST("/heinzel/note-undo", { body: { note } })));
export const useDropNote = () =>
  useChange((note: string) => unwrap(api.POST("/heinzel/note-drop", { body: { note } })));
export const useUndoJoin = () =>
  useChange((join: string) => unwrap(api.POST("/heinzel/note-tag-undo", { body: { join } })));

/** Whether Heinzels work with files here at all; else there is nothing to show of them. */
export const useFilesAble = () =>
  useQuery({
    queryKey: keys.heinzel.commandsOfAll,
    queryFn: () => unwrap(api.GET("/heinzel/commands", { params: { query: {} } })),
    retry: false,
  }).data?.able === true;

export const useFileChanges = () =>
  useQuery({
    queryKey: keys.heinzel.noteFiles,
    queryFn: () => unwrap(api.GET("/heinzel/space-changes", { params: { query: {} } })),
  });

export function useBringBackFile() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (number: number) => unwrap(api.POST("/heinzel/space-restore", { body: { number } })),
    onSuccess: (now) => {
      client.setQueryData(keys.heinzel.noteFiles, now);
      return client.invalidateQueries({ queryKey: keys.heinzel.notes.all }); // a note may link it
    },
  });
}

/** One of the shared files, as a note links it; as it was at `changed`. `large`, or as it stands in the note. */
export const sharedFile = (
  path: string,
  changed: string,
  page: number,
  size: "small" | "large",
): UseQueryOptions<Schemas["FileView"]> => ({
  queryKey: keys.heinzel.noteFile.view(path, changed, page, size),
  queryFn: () => unwrap(api.GET("/heinzel/note-file", { params: { query: { path, page, large: size === "large" } } })),
  staleTime: Number.POSITIVE_INFINITY,
  gcTime: 60_000,
  retry: false,
});
export const wholeNoteFile = (path: string) =>
  unwrap(api.GET("/heinzel/note-file-whole", { params: { query: { path } } }));

/** What can go into a note: by the words of its name, or the newest; asked again while hz still looks. */
export const useFilesToLink = (words: string, note: string) =>
  useQuery({
    queryKey: keys.heinzel.noteFile.toLink(words, note),
    queryFn: () => unwrap(api.GET("/heinzel/note-files", { params: { query: { words, note } } })),
    placeholderData: keepPreviousData,
    refetchInterval: ({ state }) => (state.data?.more ? 700 : false),
    retry: false,
  });
