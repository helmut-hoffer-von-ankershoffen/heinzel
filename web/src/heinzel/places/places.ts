// What a Heinzel can reach over MCP, and the one press that connects it. One list for the plus of a chat, its side panel
// and Settings: read passively (no server is opened for it), and a sign-in turns its row by itself in every one of them.
import { useMutation, useMutationState, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useSyncExternalStore } from "react";
import { api, authorityMiddleware, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { layOverAll, takeIn, takeInAll } from "@/api/overlay";
import { useSignInFlow } from "@/api/queries";
import type { SchemaPlaceRefreshed, SchemaToolPlace, SchemaToolPlaces } from "@/api/schema";
import { authorityEpoch, subscribeAuthority } from "@/api/token";
import { usePress } from "@/heinzel/press";
import { t } from "@/i18n";
import { announceSignedIn, useSignedInTo } from "@/layout/signedIn";

export type ToolPlace = SchemaToolPlace;
export type ToolPlaces = SchemaToolPlaces;
export type PlaceState = ToolPlace["state"];

/** It never answered yet: hz asks it right now, and what it needs is known in a moment. */
export const checking = ({ state, last_fault }: ToolPlace): boolean => state === "unknown" && !last_fault;
// One that never answered and gave a fault can still be used: it may answer the next time.
const works = (place: ToolPlace) =>
  place.state === "ready" || place.state === "signed-in" || (place.state === "unknown" && !checking(place));
export const usable = (place: ToolPlace): boolean => works(place) && !place.off_here;
/** One press makes it work: it is off, here or everywhere. */
export const isOff = (place: ToolPlace): boolean => place.state === "off" || (works(place) && place.off_here);

/** The person's own press, here or in Claude, makes it work. */
const ONE_STEP: ReadonlySet<PlaceState> = new Set(["sign-in", "expired", "in-claude"]);

/** In three groups, each in the order hz gave: what works now, what one press makes work, and the rest. */
export function grouped(places: readonly ToolPlace[]) {
  const opens = (place: ToolPlace) => ONE_STEP.has(place.state) || isOff(place);
  return {
    usable: places.filter((place) => usable(place) || checking(place)),
    open: places.filter((place) => !usable(place) && !checking(place) && opens(place)),
    rest: places.filter((place) => !usable(place) && !checking(place) && !opens(place)),
  };
}

/** The places one means with these words: each of them stands in its name or in what it is for. */
export function found(places: readonly ToolPlace[], words: string): ToolPlace[] {
  const wanted = words.toLowerCase().split(/\s+/).filter(Boolean);
  return places.filter(({ name, about }) => {
    const text = `${name} ${about} mcp`.toLowerCase();
    return wanted.every((word) => text.includes(word));
  });
}

/** From this many on, a list of places has a search field. */
export const SEARCH_FROM = 10;
/** So often the list is asked again while hz still asks a place, about 20 seconds long. */
const LOOKS = 20;

/** The list; without a session it is the one of this hz, as in Settings. Nothing is asked while `on` is false. */
export function useToolPlaces(sessionId?: string, on = true) {
  const looks = useRef(0);
  return useQuery({
    queryKey: keys.heinzel.toolPlaces.of(sessionId),
    queryFn: () =>
      unwrap(api.GET("/heinzel/tool-places", { params: { query: sessionId ? { session_id: sessionId } : {} } })),
    enabled: on,
    staleTime: 10_000,
    refetchInterval: ({ state }) => {
      if (!state.data?.account?.asking && !state.data?.places.some(checking)) looks.current = 0;
      else if (looks.current < LOOKS) {
        looks.current += 1;
        return 1000;
      }
      return false;
    },
    retry: false,
  });
}

const RUNS = new Set(["starting", "waiting"]);

/**
 * Connecting one place through hz's own sign-in (`hz system connector connect`): hz opens the maker's page on the
 * computer it runs on. `running` while it does, also when another window or device began it; `problem` when it ended
 * without a yes, in a sentence; `done` for a moment after it worked, wherever the row stands by then.
 */
export function useSignIn(place: ToolPlace) {
  const client = useQueryClient();
  const epoch = useSyncExternalStore(subscribeAuthority, authorityEpoch);
  // The key of the app's sign-in cards too: one that was pressed there runs here as well.
  const own = useMutationState({
    filters: { mutationKey: keys.system.connector.connect(place.place, epoch), exact: true, status: "success" },
    select: ({ state }) => (state.data as { id: string } | undefined)?.id,
  }).at(-1);
  const id = own ?? place.signing_in ?? null;
  const flow = useSignInFlow(id, epoch);
  const connect = useMutation({
    mutationKey: keys.system.connector.connect(place.place, epoch),
    gcTime: 16 * 60 * 1000, // as long as the maker's page can be answered
    mutationFn: () =>
      unwrap(
        api.POST("/system/connector/connect", {
          body: { name: place.place, wait: false, show: true },
          middleware: authorityMiddleware(epoch),
        }),
      ),
  });
  const step = useMutation({
    mutationFn: ({ action, flow }: { action: "open" | "cancel"; flow: string }) =>
      unwrap(api.POST(`/system/connector/${action}`, { body: { flow }, middleware: authorityMiddleware(epoch) })),
    onSuccess: () => flow.refetch(),
  });
  const { data } = flow;
  const { state } = data ?? {};
  const waits = id !== null && !flow.isError && (state === undefined || RUNS.has(state));
  useEffect(() => {
    if (!id || !state || RUNS.has(state)) return;
    if (state === "succeeded") announceSignedIn(id, place.name);
    void client.invalidateQueries({ queryKey: keys.heinzel.toolPlaces.all });
  }, [client, id, state, place.name]);
  const signedIn = useSignedInTo();
  const ended = own && (state === "failed" || state === "timed-out") ? data?.message || t("places.failed") : "";
  return {
    running: waits || connect.isPending,
    /** The maker's page is there and waits for the person's yes. */
    waiting: waits && state === "waiting",
    /** Where that page can be answered from any device; else it stands on hz's computer. */
    url: data?.progress?.finish_on === "anywhere" ? data.progress.url : "",
    code: data?.progress?.code?.trim() ?? "",
    /** What the person has to know first: hz opens the page only when they press for it. */
    asks: data?.opened == null ? (data?.progress?.asks?.trim() ?? "") : "",
    /** hz tried to open the page on its computer, and it did not open. */
    unopened: data?.opened === false,
    problem: connect.isError || step.isError || flow.isError ? t("places.failed") : ended,
    done: signedIn === place.name && usable(place),
    start: () => {
      step.reset();
      connect.mutate();
    },
    open: () => id && step.mutate({ action: "open", flow: id }),
    cancel: () => id && step.mutate({ action: "cancel", flow: id }),
  };
}

export type PlaceChange =
  | { does: "refresh-place" | "remove-place" | "show-place"; place: string }
  | { does: "disconnect"; place: string }
  /** Every connector that works in the person's Claude account; or the page where macOS lets hz read files. */
  | { does: "use-account" | "open-file-access" }
  /** With a session only in its chat, from the next question on; else for every Heinzel. */
  | { does: "switch-place"; place: string; on: boolean; session_id?: string }
  | { does: "add-place"; address: string; name?: string };

type Told<D> = Omit<Extract<PlaceChange, { does: D }>, "does">;

type Switch = Extract<PlaceChange, { does: "switch-place" }>;
/** A list once one of its places is switched. */
const switched =
  ({ place, on, session_id }: Switch) =>
  (list: ToolPlaces): ToolPlaces => ({
    ...list,
    places: list.places.map((one) =>
      one.place !== place ? one : session_id ? { ...one, off_here: !on } : { ...one, state: on ? "ready" : "off" },
    ),
  });

/** Everything else one can do to a place. hz answers with the whole list, and every list that is shown is that one. */
export function useChangePlaces() {
  const client = useQueryClient();
  const { of, all } = keys.heinzel.toolPlaces;
  /** Where it is seen: in that chat alone, or wherever places are listed. */
  const shown = ({ session_id }: Switch) => (session_id ? of(session_id) : all);
  const anew = () => {
    // What a Heinzel can use, and what of it takes room in a chat, changes with it.
    void client.invalidateQueries({ queryKey: keys.heinzel.toolPlaces.all });
    void client.invalidateQueries({ queryKey: keys.heinzel.chatToolsAll });
    void client.invalidateQueries({ queryKey: keys.heinzel.roomAll });
  };
  return usePress<ToolPlaces | SchemaPlaceRefreshed | null, PlaceChange>(
    "",
    (change) => ("place" in change ? `${change.does} ${change.place}` : change.does),
    {
      send: async (change) => {
        const { does, ...body } = change;
        switch (does) {
          case "use-account":
          case "open-file-access":
            return unwrap(api.POST(`/heinzel/${does}`));
          case "disconnect":
            await unwrap(api.POST("/system/connector/disconnect", { body: { name: change.place } }));
            return null;
          case "switch-place":
            return unwrap(api.POST("/heinzel/switch-place", { body: body as Told<"switch-place"> }));
          case "add-place":
            return unwrap(api.POST("/heinzel/add-place", { body: body as Told<"add-place"> }));
          default:
            return unwrap(api.POST(`/heinzel/${does}`, { body: { place: change.place } }));
        }
      },
      shows: (change) =>
        change.does === "switch-place" ? layOverAll(client, shown(change), switched(change)) : undefined,
      takes: async (now, change) => {
        if (change.does === "switch-place") {
          await takeInAll(client, shown(change), switched(change));
          if (now && "places" in now) await takeIn(client, of(change.session_id), now);
        }
        anew();
      },
      refused: anew,
    },
  );
}
