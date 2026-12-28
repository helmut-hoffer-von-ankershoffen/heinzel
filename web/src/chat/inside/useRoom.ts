// The room of one chat for its sign, its window and the side panel: read once an answer is there and again after each,
// and moved by the numbers that come along while an answer grows.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { layOverAll, takeIn } from "@/api/overlay";
import type { components, SchemaSessionMessage } from "@/api/schema";
import { showInChat } from "@/chat/showInChat";
import { useSettingsTarget } from "@/components/SettingsShortcut";
import { useChangePlaces, useToolPlaces } from "@/heinzel/places/places";
import { usePress } from "@/heinzel/press";
import { CONNECTORS, PLUGINS } from "@/layout/settingsSections";
import type { RoomActions } from "./RoomView";
import { leftAfter, type RoomItem, tokensOf } from "./room";

type ChatContext = components["schemas"]["heinzel__modules__heinzel___context_models__ChatContext"];

/** What an answer that runs has in mind now, from its stream. */
export type LiveRoom = { used: number; limit: number | null };

/** The numbers of a `context` event, else null. */
export function liveRoom({ event, data }: { event: string; data: unknown }): LiveRoom | null {
  if (event !== "context" || !data || typeof data !== "object") return null;
  const { used, limit } = data as Record<string, unknown>;
  return typeof used === "number" ? { used, limit: typeof limit === "number" ? limit : null } : null;
}

/** A growing answer counts in steps: each one draws the whole chat, and a hundred of 200,000 are not to be seen. */
const STEP = 100;
export const grownTokens = (text: string): number => Math.floor(tokensOf(text) / STEP) * STEP;

/**
 * The room of a chat, and whether its window is open. `ask`: also before the first answer, as in the side panel.
 * `growing`: about how much of the answer is written already (`grownTokens`).
 */
export function useRoom(sessionId: string, messages: readonly SchemaSessionMessage[], ask: boolean, growing = 0) {
  const newest = messages.at(-1)?.id ?? "";
  const [live, setLive] = useState<(LiveRoom & { newest: string }) | null>(null);
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const now = useRef(newest);
  now.current = newest;
  const answered = messages.some(({ role }) => role === "assistant");
  const read = useQuery({
    queryKey: keys.heinzel.room.of(sessionId, newest),
    queryFn: () => unwrap(api.GET("/heinzel/chat-context", { params: { query: { session_id: sessionId } } })),
    enabled: answered || ask,
    placeholderData: (previous) => (previous?.session_id === sessionId ? previous : undefined),
    retry: false,
  });
  // What the answer said of itself holds until what hz counts after it is there.
  const grows = live && (live.newest === newest || read.isPlaceholderData);
  const counted = read.data;
  const room = counted && {
    ...counted,
    ...(grows ? { used: live.used, limit: live.limit ?? counted.limit } : {}),
    talk: counted.talk + growing,
    questions_left: leftAfter(counted, growing),
  };
  return {
    read,
    room: room ?? null,
    /** The sign has something to show: an answer is there. */
    shown: answered && !!room?.talk_room,
    open,
    button,
    toggle: () => setOpen((was) => !was),
    close: () => {
      setOpen(false);
      button.current?.focus();
    },
    hear: (event: { event: string; data: unknown }) => {
      const heard = liveRoom(event);
      if (heard) setLive({ ...heard, newest: now.current });
    },
  };
}
export type ChatRoom = ReturnType<typeof useRoom>;

const FIRST_WORDS = 90;
const messageRow = (seq: number) => document.getElementById(`message-${seq}`);

/** What a press in the view does. `leave` makes room for what it goes to. */
export function useRoomActions(
  sessionId: string,
  messages: readonly SchemaSessionMessage[],
  leave: () => void,
  /** The talk may not be on the screen, as on its page: then nothing leads to a message. */
  apart = false,
): RoomActions {
  const client = useQueryClient();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const connectors = useSettingsTarget(CONNECTORS);
  const plugins = useSettingsTarget(PLUGINS);
  const anew = () => {
    void client.invalidateQueries({ queryKey: keys.heinzel.room.all(sessionId) });
    void client.invalidateQueries({ queryKey: keys.heinzel.inside.all(sessionId) });
    void client.invalidateQueries({ queryKey: keys.heinzel.things.all(sessionId) });
  };
  const change = useMutation({
    mutationFn: (what: { sumUp: true } | { file: string }): Promise<unknown> =>
      "file" in what
        ? unwrap(api.POST("/heinzel/file-drop", { body: { session_id: sessionId, file: what.file } }))
        : unwrap(api.POST("/heinzel/sum-up", { body: { session_id: sessionId } })),
    onSettled: anew,
  });
  const newest = messages.at(-1)?.id ?? "";
  const length = usePress<ChatContext, number | null>(sessionId, "sum up at", {
    send: (kb) => unwrap(api.POST("/heinzel/sum-up-at", { body: { session_id: sessionId, kb } })),
    // The summary of a talk stands under the same key, and has no length to choose.
    shows: (kb) =>
      layOverAll<ChatContext>(client, keys.heinzel.room.all(sessionId), (now) =>
        "lengths" in now ? { ...now, sums_up_at: kb } : now,
      ),
    takes: async (now) => {
      await takeIn(client, keys.heinzel.room.of(sessionId, newest), now);
      anew();
    },
    refused: anew,
  });
  const places = useToolPlaces(sessionId).data?.places;
  const switches = useChangePlaces();
  const [off, setOff] = useState<{ place: string; name: string } | null>(null);
  const turn = (which: { place: string; name: string }, on: boolean) =>
    switches.mutate(
      { does: "switch-place", place: which.place, on, session_id: sessionId },
      { onSuccess: () => setOff(on ? null : which) },
    );
  const stop = useMutation({
    mutationFn: () => unwrap(api.POST("/heinzel/stop-sum-up", { body: { session_id: sessionId } })),
  });
  const ofId = (id: string) => messages.find((message) => message.id === id);
  return {
    act: ({ can, id }: RoomItem) => {
      if (can === "remove" && id) return change.mutate({ file: id });
      leave();
      if (can === "connection-settings") return void navigate(connectors);
      if (can === "plugin-settings") return void navigate(plugins);
      void navigate({ pathname: `/heinzel/${sessionId}`, search: params.toString() });
    },
    switchOff: ({ what, id, name }) => {
      if (what !== "mcp-server") return null;
      const place = places?.find((one) => one.yes_as === `mcp:${id}` || one.name === name);
      return place && !place.off_here ? () => turn(place, false) : null;
    },
    off: off && { name: off.name, undo: () => turn(off, true) },
    goTo: (id) => {
      const seq = ofId(id)?.seq;
      if (seq === undefined || (apart && !messageRow(seq))) return null;
      return () => {
        leave();
        // After what covered the chat has left.
        requestAnimationFrame(() => showInChat(messageRow(seq)));
      };
    },
    text: (id) => {
      const words = (ofId(id)?.text ?? "").replace(/\s+/g, " ").trim();
      return words.length > FIRST_WORDS ? `${words.slice(0, FIRST_WORDS).trimEnd()}…` : words;
    },
    sumUp: () => change.mutate({ sumUp: true }),
    sumUpAt: (kb) => length.mutate(kb),
    sums: change.isPending && "sumUp" in change.variables,
    stopSummingUp: () => stop.mutate(),
    busy: change.isPending || switches.isPending,
    problem: (length.error ?? change.error ?? switches.error)?.message ?? null,
  };
}
