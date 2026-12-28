// What a Heinzel did in its last nights, as the API gives it (`hz heinzel dreams`), and Undo for each thing it did.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { heinzelChanged } from "@/heinzel/changed";
import type { Full } from "@/heinzel/jobs/types";

export type Nights = Full<components["schemas"]["DreamNights"]>;
export type Night = Nights["nights"][number];

function mine(sessionId: string, answer: { session_id: string }): Nights {
  if (answer.session_id !== sessionId) throw new Error("These nights belong to another Heinzel.");
  return answer as Nights;
}

export const useLastNight = (sessionId: string) =>
  useQuery({
    queryKey: keys.heinzel.nights(sessionId),
    queryFn: async () =>
      mine(
        sessionId,
        await unwrap(api.GET("/heinzel/dreams", { params: { query: { session_id: sessionId, limit: 1 } } })),
      ),
    retry: false,
  });

export function useUndoNight(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ night, number }: { night: string; number: number }) =>
      mine(
        sessionId,
        await unwrap(api.POST("/heinzel/undo-dream", { body: { session_id: sessionId, night, number } })),
      ),
    // Taken back or not, what stands now is shown before anything is pressed again.
    onSettled: () => {
      void heinzelChanged(client, [sessionId]);
      return client.invalidateQueries({ queryKey: keys.heinzel.nights(sessionId) });
    },
  });
}
