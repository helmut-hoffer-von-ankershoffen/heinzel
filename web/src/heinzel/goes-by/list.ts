// What a Heinzel goes by, as hz lists it (`goes-by`), the presses that change what counts, and the words of a file's row.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { pages } from "@/chat/inside/room";
import type { Full } from "@/heinzel/jobs/types";
import { momentWords } from "@/heinzel/jobs/when";
import { t } from "@/i18n";

export type All = Full<components["schemas"]["GoesBy"]>;
export type Row = All["rows"][number];
type Where = Pick<Row, "folder" | "path">;
export type Press = Where & ({ do: "switch"; on: boolean } | { do: "yes"; digest: string });

/** `newest`: the newest message of the chat, for an answer changes what the last one had. */
export const useGoesBy = (sessionId: string, newest: string) =>
  useQuery({
    queryKey: keys.heinzel.goesBy(sessionId, "all", newest),
    queryFn: async () =>
      (await unwrap(api.GET("/heinzel/goes-by", { params: { query: { session_id: sessionId } } }))) as All,
    placeholderData: (before) => (before?.session_id === sessionId ? before : undefined),
    refetchOnMount: "always",
    retry: false,
  });

/** What the file says now, and the text that counted before. */
export const useFileText = (sessionId: string, { folder, path, digest }: Where & Pick<Row, "digest">) =>
  useQuery({
    queryKey: keys.heinzel.goesBy(sessionId, "file", folder, path, digest),
    queryFn: () =>
      unwrap(api.GET("/heinzel/instructions-changes", { params: { query: { session_id: sessionId, folder, path } } })),
    refetchOnMount: "always",
    retry: false,
  });

export function usePressFile(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ folder, path, ...press }: Press) => {
      const file = { session_id: sessionId, folder, path };
      return (await (press.do === "switch"
        ? unwrap(api.POST("/heinzel/instructions-switch", { body: { ...file, on: press.on } }))
        : unwrap(api.POST("/heinzel/instructions-yes", { body: { ...file, digest: press.digest } })))) as All;
    },
    onSuccess: async (now) => {
      await client.cancelQueries({ queryKey: keys.heinzel.goesBy(sessionId, "all") });
      client.setQueriesData({ queryKey: keys.heinzel.goesBy(sessionId, "all") }, now);
    },
    // A yes to a text that is another one by now: the list shows the new one.
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.goesBy(sessionId, "all") }),
  });
}

/** So many letters make one token, about; the size is said in pages. */
const LETTERS = 4;
export const sizeWords = (letters: number): string => pages(letters / LETTERS);

export function whoChanged({ by, by_name: name }: Pick<Row, "by" | "by_name">): string {
  return by === "heinzel" ? name || t("goesBy.aHeinzel") : t("goesBy.unknown");
}

/** "changed yesterday at 14:05 by Pip"; without a name where the app says it otherwise. */
export function changedWords(row: Pick<Row, "at" | "by" | "by_name">, zone: string | undefined): string {
  if (!row.at) return "";
  const when = momentWords(row.at, zone);
  if (row.by === "you" || row.by === "hz") return t("goesBy.changed", { when });
  return t("goesBy.changedBy", { when, who: whoChanged(row) });
}

/** How it stands now, in a few words. */
export function standsWords({ state, last, changed }: Pick<Row, "state" | "last" | "changed">): string {
  if (state === "waits") return t("goesBy.waits");
  if (state === "off") return t("goesBy.off");
  if (changed) return t("goesBy.last.other");
  return t(`goesBy.last.${last}`);
}

/** The question a changed file waits with; `where`: said outside of the list of its folder. */
export function asksWords(row: Row, where = false): string {
  const file = where ? t("goesBy.fileIn", { file: row.path, folder: row.folder_name }) : row.path;
  if (row.by === "heinzel") return t("goesBy.asks", { who: whoChanged(row), file });
  return t(row.outside ? "goesBy.asksOutside" : "goesBy.asksUnsure", { file });
}

/** Why a file is not taken, in a sentence; empty where it is. */
export const whyWords = ({ why, same_as: file, named_in: by }: Pick<Row, "why" | "same_as" | "named_in">): string =>
  [why && t(`goesBy.why.${why}`, { file }), by && t("goesBy.namedIn", { file: by })].filter(Boolean).join(" ");
