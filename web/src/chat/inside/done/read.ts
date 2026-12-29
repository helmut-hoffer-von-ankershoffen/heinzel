// What the tab "Done" reads: three lists in pieces, and one entry of them when it is opened. Nothing is asked again by
// the clock; a new message in the chat renews what is shown.
import { type InfiniteData, useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { ApiError, api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaDoneCall } from "@/api/schema";
import { HEARTBEAT } from "@/lib/refreshFeedback";

const TYPED_MS = 300;
/** How often something that is still at work is read again. */
const GROWS_MS = 2_000;

/** What was typed, once the typing rests. */
export function useRested(typed: string): string {
  const [rested, setRested] = useState(typed);
  useEffect(() => {
    const timer = window.setTimeout(() => setRested(typed.trim()), TYPED_MS);
    return () => window.clearTimeout(timer);
  }, [typed]);
  return rested;
}

/** Read the lists again after each message. */
export function useRenewed(sessionId: string, newest: string): void {
  const client = useQueryClient();
  const seen = useRef(newest);
  useEffect(() => {
    if (seen.current === newest) return;
    seen.current = newest;
    void client.invalidateQueries({ queryKey: keys.heinzel.done.all(sessionId) });
  }, [client, sessionId, newest]);
}

type Piece = { before?: string };
const inPieces = {
  initialPageParam: "",
  getNextPageParam: (last: Piece) => last.before || undefined,
  placeholderData: <T>(previous: T) => previous,
  retry: false,
  staleTime: 0,
} as const;

export const useFiles = (sessionId: string, words = "") =>
  useInfiniteQuery({
    ...inPieces,
    queryKey: keys.heinzel.done.files(sessionId, words),
    queryFn: ({ pageParam: before }) =>
      unwrap(api.GET("/heinzel/done-files", { params: { query: { session_id: sessionId, before, words } } })),
  });

/** All changes of one file, named by the newest of them. */
export const useChanges = (sessionId: string, file: string) =>
  useInfiniteQuery({
    ...inPieces,
    queryKey: keys.heinzel.done.changes(sessionId, file),
    queryFn: ({ pageParam: before }) =>
      unwrap(api.GET("/heinzel/done-files", { params: { query: { session_id: sessionId, before, file } } })),
  });

export const useWorks = (sessionId: string, words = "") =>
  useInfiniteQuery({
    ...inPieces,
    queryKey: keys.heinzel.done.works(sessionId, words),
    queryFn: ({ pageParam: before }) =>
      unwrap(api.GET("/heinzel/done-work", { params: { query: { session_id: sessionId, before, words } } })),
  });

export const useCalls = (sessionId: string, words = "", tool = "", failed = false) =>
  useInfiniteQuery({
    ...inPieces,
    queryKey: keys.heinzel.done.calls(sessionId, words, tool, failed),
    queryFn: ({ pageParam: before }) =>
      unwrap(
        api.GET("/heinzel/done-calls", { params: { query: { session_id: sessionId, before, words, tool, failed } } }),
      ),
  });

export const useFile = (sessionId: string, open: string) =>
  useQuery({
    queryKey: keys.heinzel.done.file(sessionId, open),
    queryFn: () => unwrap(api.GET("/heinzel/done-files", { params: { query: { session_id: sessionId, open } } })),
    select: ({ opened }) => opened,
    retry: false,
  });

/** One command or sub-Heinzel, growing while it works; the earlier lines of a long output come before what is there. */
export const useWork = (sessionId: string, open: string) =>
  useInfiniteQuery({
    queryKey: keys.heinzel.done.work(sessionId, open),
    initialPageParam: 0,
    queryFn: ({ pageParam: until }) =>
      unwrap(api.GET("/heinzel/done-work", { params: { query: { session_id: sessionId, open, until } } })),
    getNextPageParam: ({ opened }) => (opened && (opened.first ?? 1) > 1 ? opened.first : undefined),
    refetchInterval: ({ state }) => (state.data?.pages[0]?.opened?.running ? GROWS_MS : false),
    retry: false,
    meta: HEARTBEAT,
  });

/** One call; `all`: nothing of it cut. `live`: its answer is still worked on, so hz may not have its words yet. */
export const useCall = (sessionId: string, { id: open, status }: SchemaDoneCall, all: boolean, live: boolean) =>
  useQuery({
    queryKey: keys.heinzel.done.call(sessionId, open, status, all ? "all" : "beginning"),
    queryFn: () =>
      unwrap(
        api.GET("/heinzel/done-calls", { params: { query: { session_id: sessionId, open, ...(all && { all }) } } }),
      ),
    select: ({ opened }) => opened,
    placeholderData: (previous) => previous, // what is there stays while the end of it, or the rest, is read
    refetchInterval: ({ state }) =>
      status === "running" || state.data?.opened?.coming || (live && state.data?.opened?.copy_kept === "no")
        ? GROWS_MS
        : false,
    retry: false,
    meta: HEARTBEAT,
  });

/** An older hz has no such list: then nothing is said about it. */
export const isMissing = (error: unknown): boolean => error instanceof ApiError && error.status === 404;

export const piecesOf = <T>(data: InfiniteData<T> | undefined): T[] => data?.pages ?? [];
