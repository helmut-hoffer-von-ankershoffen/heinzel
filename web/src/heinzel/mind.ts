// The page a Heinzel keeps about itself (ADR 0218), in its parts: what it knows about the person, what it learned, who
// it works with. hz writes two parts itself and keeps the list of what to do; those have their own places here.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { tellOtherWindows } from "@/heinzel/changed";
import { HEARTBEAT } from "@/lib/refreshFeedback";
import { fileWords } from "@/notes/fileLinks";

export type Part = { heading: string; text: string; by_hz: boolean };
export type Mind = {
  row: { mark: { strangers: boolean }; tags: string[] };
  sections: Part[];
  /** The notes its text links to; `note` is null for one that nobody wrote yet. */
  links_to: { title: string; note: string | null; deleted?: string | null }[];
};

const RESTING_MS = 20_000;
const TO_DO = "To do";

export const useMind = (sessionId: string) =>
  useQuery({
    queryKey: keys.heinzel.mind(sessionId),
    queryFn: () => unwrap(api.GET("/heinzel/note", { params: { query: { heinzel: sessionId } } })),
    retry: false,
    refetchInterval: ({ state }) => (state.error ? false : RESTING_MS),
    meta: HEARTBEAT,
  });

/** What is worth a place: what somebody has written, and neither what hz writes nor the list. */
export const partsOf = ({ sections }: Mind): Part[] =>
  sections.filter(({ heading, text, by_hz }) => !by_hz && heading !== TO_DO && text.trim() !== "");

/** One part anew. `before` is the text the person saw: hz refuses when the Heinzel has written there since. */
export function useSavePart(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (part: { heading: string; text: string; before: string }) =>
      unwrap(api.POST("/heinzel/note-section-save", { body: { heinzel: sessionId, ...part } })),
    onSuccess: async (now) => {
      // A read that began before the press must not bring back what stood before it.
      await client.cancelQueries({ queryKey: keys.heinzel.mind(sessionId) });
      client.setQueryData(keys.heinzel.mind(sessionId), now);
      tellOtherWindows([sessionId]);
    },
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.mind(sessionId) }),
  });
}

const FILE_LINK = /\]\((?!\w+:|\/\/|#)([^()\s]+)\.md\)/g;

/**
 * Its links lead from file to file, for every editor; here they open the note, or are words where there is none. A file
 * or a picture is only its name here: it is seen on the page of a note.
 */
export function linkedText(text: string, links: Mind["links_to"]): string {
  return fileWords(text).replace(FILE_LINK, (whole, way: string) => {
    let title = way.split("/").at(-1) ?? "";
    try {
      title = decodeURIComponent(title);
    } catch {
      return whole;
    }
    const found = links.find((one) => one.title.toLocaleLowerCase() === title.toLocaleLowerCase());
    return found?.note ? `](/heinzel/note/${found.note})` : whole;
  });
}
