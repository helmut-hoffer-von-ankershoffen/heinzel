// A Heinzel that moves to another workspace of this person (ADR 0225): where it is, and the presses about it.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";

export type HeinzelMove = components["schemas"]["HeinzelMove"];

/** On its way something is new every few seconds; at home hardly ever. */
const SOON = 3_000;
const LATER = 20_000;

export const useMove = (heinzel: string) =>
  useQuery({
    queryKey: keys.heinzel.move(heinzel),
    queryFn: () => unwrap(api.GET("/heinzel/heinzel-move", { params: { query: { heinzel } } })),
    refetchInterval: ({ state }) => (state.data && ["waits", "packs", "asks"].includes(state.data.way) ? SOON : LATER),
  });

type Press =
  | { what: "start"; connection: string }
  | { what: "stop" }
  | { what: "back" }
  | { what: "allow"; shown: string; yes: boolean };

function press(heinzel: string, now: Press) {
  switch (now.what) {
    case "start":
      return api.POST("/heinzel/heinzel-move-start", { body: { heinzel, connection: now.connection } });
    case "stop":
      return api.POST("/heinzel/heinzel-move-stop", { body: { heinzel } });
    case "back":
      return api.POST("/heinzel/heinzel-move-take-back", { body: { heinzel } });
    case "allow":
      return api.POST("/heinzel/heinzel-move-allow", { body: { heinzel, shown: now.shown, yes: now.yes } });
  }
}

/** Whatever comes of a press, its page, its chat and the list may look different now. */
export function useMovePress(heinzel: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (now: Press) => unwrap(press(heinzel, now)),
    onSettled: () => client.invalidateQueries({ queryKey: keys.heinzel.all }),
  });
}
