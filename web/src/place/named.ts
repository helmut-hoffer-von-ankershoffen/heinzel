// The places a person named, as the API gives them (`hz system place named`, ADR 0264), and what can be done with one.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type SchemaNamedPlaceView, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { t } from "@/i18n";
import { HEARTBEAT } from "@/lib/refreshFeedback";
import { tellTheApp } from "./device";
import { tellWhere } from "./where";

/** A phone tells hz when it comes and goes; the open page looks as often as hz does. */
const LOOKS_MS = 30_000;

export const useNamedPlaces = (enabled = true) =>
  useQuery({
    enabled,
    queryKey: keys.system.namedPlaces,
    queryFn: () => unwrap(api.GET("/system/place/named")),
    staleTime: 0,
    refetchInterval: ({ state }) => (state.error ? false : LOOKS_MS),
    meta: HEARTBEAT,
  });

type Change =
  | { what: "change"; place: string; name: string; km: number }
  | { what: "forget"; place: string; sure: boolean }
  | { what: "restore"; place: SchemaNamedPlaceView };

export function useChangeNamedPlaces() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (change: Change) => {
      if (change.what === "change") {
        const { place, name, km } = change;
        return unwrap(api.POST("/system/place/change-named", { body: { place, name, km } }));
      }
      if (change.what === "forget")
        return unwrap(api.POST("/system/place/forget-named", { body: { place: change.place, sure: change.sure } }));
      const { id, name, km, point } = change.place;
      return unwrap(api.POST("/system/place/restore-named", { body: { place: id, name, km, point } }));
    },
    onSuccess: (now) => {
      client.setQueryData(keys.system.namedPlaces, now);
      tellTheApp();
    },
  });
}

/** Name where the person is now, by the press on it. The answer also has what stood there before, for Undo. */
export function useNameHere() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (name: string) => {
      const measured = tellWhere({ ask: true }); // at once: the system takes only a press of just now
      const { places: old } = await unwrap(api.GET("/system/place/named"));
      await measured; // whatever it says: an iPhone may know it, and hz says why when nobody does
      const now = await unwrap(api.POST("/system/place/name-here", { body: { name } }));
      const place = now.places.find((each) => !old.some(({ point }) => point === each.point));
      return { now, place, before: old.find(({ id }) => id === place?.id) };
    },
    onSuccess: ({ now }) => {
      client.setQueryData(keys.system.namedPlaces, now);
      tellTheApp(); // which keeps the exact middle, where this is one
    },
  });
}

/** "500 m", "1.5 km". */
export const distanceWords = (km: number): string =>
  km < 1 ? t("named.metres", { much: Math.round(km * 1000) }) : t("named.km", { much: Number(km.toFixed(1)) });
