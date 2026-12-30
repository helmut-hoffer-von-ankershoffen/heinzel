// The parameters of the app's address, and how to change one of them. The router draws each new address when there is
// time, and on a busy device, or while a part of the app is still being loaded, much later: until then its own
// `useSearchParams` hands the older parameters to a change, which then takes back what was changed since. Somebody opened
// the tab "Done", the new Heinzel was confirmed a moment later, and "Customize" stood there again. A change made with
// these starts from the newest address, drawn or not.
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useContext, useEffect, useRef } from "react";
import {
  type NavigateOptions,
  UNSAFE_DataRouterContext as RouterContext,
  type SetURLSearchParams,
  useSearchParams as useDrawnParams,
  useLocation,
} from "react-router";
import type { SchemaSessionList } from "@/api/client";
import { keys } from "@/api/keys";
import { defaultHeinzel, rememberedHeinzel } from "@/chat/defaultHeinzel";
import { largeIn, tabIn } from "@/chat/inside/parts";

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
export function useSearchParams(): [URLSearchParams, SetURLSearchParams] {
  const [drawn, setDrawn] = useDrawnParams();
  const newest = useNewestParams();
  const change = useCallback<SetURLSearchParams>(
    (next, options) => setDrawn(typeof next === "function" ? next(newest()) : next, options),
    [setDrawn, newest],
  );
  return [drawn, change];
}

/** What a write sets, and with null what it takes away. */
type Change = Record<string, string | null>;
/** Where what is written shows: in the Heinzel's chat, or among the older records at the end of its tab "Done". */
type Where = "chat" | "done";

const KEPT = "hz:address-kept";
const slot = (sessionId: string, where: Where) => `hz.address.${where}.${sessionId}`;
function keptFor(name: string): Change | null {
  try {
    return JSON.parse(sessionStorage.getItem(name) ?? "null");
  } catch {
    return null;
  }
}
function keep(name: string, change: Change | null): void {
  try {
    if (change) sessionStorage.setItem(name, JSON.stringify(change));
    else sessionStorage.removeItem(name);
  } catch {
    // Without storage it is only not brought back: hz has it all the same.
  }
}

/**
 * Writes what belongs to one Heinzel, such as the review that a late answer brings, into the address. When it comes the
 * person may have gone to another one's chat, or to another tab: their address stays as it is, and what came is kept in
 * this window until this Heinzel's chat, or its "Done", is open again. Then it is there.
 */
export function useParamsOf(sessionId: string, where: Where): (change: Change, options?: NavigateOptions) => void {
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
    if (where === "chat") return true;
    // Large, a review in the address opens "Done": nobody is taken there from another tab. Small, it has no address.
    return large ? tabIn(params) === "done" : shown.current;
  }, [client, newest, sessionId, where]);

  const put = useCallback(
    (change: Change, options: NavigateOptions = { replace: true }) =>
      setParams((now) => {
        for (const [key, value] of Object.entries(change)) value === null ? now.delete(key) : now.set(key, value);
        return now;
      }, options),
    [setParams],
  );

  const name = slot(sessionId, where);
  // biome-ignore lint/correctness/useExhaustiveDependencies: looked at again with each address that is drawn
  useEffect(() => {
    const bring = () => {
      const kept = keptFor(name);
      if (!kept || !isOpen()) return;
      const params = new URLSearchParams(newest().search);
      const brought = Object.entries(kept).filter(([, value]) => value !== null);
      // It is there, or something newer is: only an address that has neither gets it.
      if (brought.some(([key]) => params.has(key))) keep(name, null);
      else put(kept);
    };
    bring();
    window.addEventListener(KEPT, bring);
    return () => window.removeEventListener(KEPT, bring);
  }, [name, isOpen, newest, put, pathname, search]);

  return useCallback(
    (change, options) => {
      if (isOpen()) {
        // A second review can have opened in the very same chat or tab while the first was being prepared.
        const current = new URLSearchParams(newest().search);
        const original = new URLSearchParams(search);
        const newer = (key: string) =>
          key.endsWith("-chat") && current.has(key) && current.get(key) !== original.get(key);
        if (!Object.keys(change).some(newer)) put(change, options);
        return;
      }
      const kept = { ...keptFor(name), ...change };
      keep(name, Object.values(kept).some((value) => value !== null) ? kept : null);
      window.dispatchEvent(new Event(KEPT));
    },
    [isOpen, name, newest, put, search],
  );
}
