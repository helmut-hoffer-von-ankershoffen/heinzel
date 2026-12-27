// What the panel reads, and only while it is open: a closed panel asks hz nothing.
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";

/** How full its memory is, what this chat cost and what each level costs; read again after each answer (`newest`). */
export const useChatInside = (sessionId: string, newest: string) =>
  useQuery({
    queryKey: keys.heinzel.inside.of(sessionId, newest),
    queryFn: () => unwrap(api.GET("/heinzel/chat-inside", { params: { query: { session_id: sessionId } } })),
    placeholderData: (previous) => (previous?.session_id === sessionId ? previous : undefined),
    retry: false,
  });

/** Every place it can use; `place`: with the single things of that one. */
export const useChatTools = (sessionId: string, place = "", enabled = true) =>
  useQuery({
    queryKey: keys.heinzel.chatTools(sessionId, place),
    queryFn: () => unwrap(api.GET("/heinzel/chat-tools", { params: { query: { session_id: sessionId, place } } })),
    retry: false,
    enabled,
  });

/** What was used today and this month, the same read as on the Heinzel's page. */
export const useSpent = (period: "today" | "month") =>
  useQuery({
    queryKey: keys.ai.usage(period),
    queryFn: () => unwrap(api.GET("/ai/usage", { params: { query: { period, by: "heinzel" } } })),
    retry: false,
  });
