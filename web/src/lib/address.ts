// The parameters of the app's address, and how to change one of them. The router draws each new address when there is
// time, and on a busy device, or while a part of the app is still being loaded, much later: until then its own
// `useSearchParams` hands the older parameters to a change, which then takes back what was changed since. Somebody opened
// the tab "Done", the new Heinzel was confirmed a moment later, and "Customize" stood there again. A change made with
// these starts from the newest address, drawn or not.
import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { useCallback, useContext, useEffect, useRef, useSyncExternalStore } from "react";
import {
  createSearchParams,
  type NavigateOptions,
  UNSAFE_DataRouterContext as RouterContext,
  type SetURLSearchParams,
  type URLSearchParamsInit,
  useSearchParams as useDrawnParams,
  useLocation,
} from "react-router";
import type { SchemaSessionList } from "@/api/client";
import { keys } from "@/api/keys";
import { authorityEpoch, subscribeAuthority } from "@/api/token";
import { defaultHeinzel, rememberedHeinzel } from "@/chat/defaultHeinzel";
import { largeIn, type REVIEWS, tabIn } from "@/chat/inside/parts";
import { onSignOut } from "./keptDrafts";

type Address = { pathname: string; search: string };

/** Reads the address as it is now, also one that is not drawn yet. Ask at the press, not before. */
export function useNewestAddress(): () => Address {
  const router = useContext(RouterContext)?.router;
  const { pathname, search } = useLocation();
  // Outside the app's router, as in the test of one part, what is drawn is all there is.
  return useCallback(() => router?.state.location ?? { pathname, search }, [router, pathname, search]);
}

/** Reads the parameters as they are now, also those of an address that is not drawn yet. */
export function useNewestParams(): () => URLSearchParams {
  const newest = useNewestAddress();
  return useCallback(() => new URLSearchParams(newest().search), [newest]);
}

/** The parameters that are drawn, and a way to change them that keeps every other change. */
export function useSearchParams(defaultInit?: URLSearchParamsInit): [URLSearchParams, SetURLSearchParams] {
  const [drawn, setDrawn] = useDrawnParams(defaultInit);
  const newest = useNewestParams();
  // Plugin views can supply defaults. The router merges them for reads until the first write. Do the same for
  // callbacks, including when a newer address has changed or removed one of the defaulted keys.
  const defaults = useRef(defaultInit === undefined ? null : createSearchParams(defaultInit));
  const change = useCallback<SetURLSearchParams>(
    (next, options) => {
      if (typeof next === "function") {
        const now = newest();
        const initial = defaults.current;
        if (initial) {
          for (const key of new Set(initial.keys())) {
            if (!now.has(key)) for (const value of initial.getAll(key)) now.append(key, value);
          }
        }
        next = next(now);
      }
      defaults.current = null;
      setDrawn(next, options);
    },
    [setDrawn, newest],
  );
  return [drawn, change];
}

/** What a write sets, and with null what it takes away. */
type Change = Record<string, string | null>;
type Review = (typeof REVIEWS)[number] | "agent-chat" | "approval-chat";
type Write = (change: Change, options?: NavigateOptions) => void;
type ReviewRequest = { ready?: Change };

const KEPT = "hz:address-kept";
// Keep only in this app instance. No review link survives signing out, even when the tab stays open.
let waiting = new WeakMap<QueryClient, Map<string, ReviewRequest>>();
onSignOut(() => {
  waiting = new WeakMap();
});

/**
 * Call the returned function at the press, before awaiting the answer. Only the most recent press for this kind of
 * review on this Heinzel can still update its link. A late answer waits for the right chat or Done tab to reopen.
 */
export function useReviewLink(sessionId: string, review: Review): () => Write {
  const inChat = review === "agent-chat" || review === "approval-chat";
  const client = useQueryClient();
  const { pathname, search } = useLocation();
  const newest = useNewestAddress();
  const [, setParams] = useSearchParams();
  const shown = useRef(false);
  useEffect(() => {
    shown.current = true;
    return () => {
      shown.current = false;
    };
  }, []);

  const isOpen = useCallback(() => {
    const now = newest();
    const params = new URLSearchParams(now.search);
    const [large, linked] = [largeIn(now.pathname), params.get("chat")];
    // On the way from one to another the page and the chat name two: then it is neither's.
    const named = [large, linked?.startsWith("hz-") ? linked : null].filter((id) => id !== null);
    if (named.length === 0) {
      const { sessions } = client.getQueryData<SchemaSessionList>(keys.heinzel.sessions) ?? {};
      const usual = sessions ? defaultHeinzel(sessions, rememberedHeinzel()) : rememberedHeinzel();
      if (usual ? usual !== sessionId : !shown.current) return false;
    } else if (named.some((id) => id !== sessionId)) return false;
    if (inChat) return true;
    // Large, a review in the address opens "Done": nobody is taken there from another tab. Small, it has no address.
    return large ? tabIn(params) === "done" : shown.current;
  }, [client, inChat, newest, sessionId]);

  const put = useCallback(
    (change: Change, options: NavigateOptions = { replace: true }) =>
      setParams((now) => {
        for (const [key, value] of Object.entries(change)) value === null ? now.delete(key) : now.set(key, value);
        return now;
      }, options),
    [setParams],
  );

  const authority = useSyncExternalStore(subscribeAuthority, authorityEpoch);
  const name = `${authority}.${review}.${sessionId}`;
  // biome-ignore lint/correctness/useExhaustiveDependencies: looked at again with each address that is drawn
  useEffect(() => {
    const bring = () => {
      const pending = waiting.get(client);
      const request = pending?.get(name);
      if (!request?.ready || authorityEpoch() !== authority || !isOpen()) return;
      const { ready } = request;
      if (review in ready) pending?.delete(name);
      else delete request.ready;
      // A link opened explicitly takes precedence over one that waited for this view.
      if (!new URLSearchParams(newest().search).has(review)) put(ready);
    };
    bring();
    window.addEventListener(KEPT, bring);
    return () => window.removeEventListener(KEPT, bring);
  }, [authority, client, name, isOpen, newest, put, pathname, review, search]);

  return useCallback((): Write => {
    const pending = waiting.get(client) ?? new Map<string, ReviewRequest>();
    waiting.set(client, pending);
    // Two rows can open the same kind of review. The second press supersedes the first, in either reply order.
    const request: ReviewRequest = {};
    pending.set(name, request);
    const original = new URLSearchParams(search).get(review);
    return (change, options) => {
      if (authorityEpoch() !== authority || pending.get(name) !== request) return;
      if (isOpen()) {
        const current = new URLSearchParams(newest().search).get(review);
        if (current === null || current === original) put(change, options);
        // The first write may be only the request id. Its answer still needs this slot.
        if (review in change) pending.delete(name);
        return;
      }
      if (!Object.values(change).some((value) => value !== null)) {
        pending.delete(name);
        return;
      }
      request.ready = change;
      window.dispatchEvent(new Event(KEPT));
    };
  }, [authority, client, isOpen, name, newest, put, review, search]);
}
