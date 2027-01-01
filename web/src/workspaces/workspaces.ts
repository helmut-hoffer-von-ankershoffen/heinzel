// The other workspaces of this person (ADR 0219): what stands, and the presses that change it.
import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { heardOf } from "@/api/there";

export type Workspaces = components["schemas"]["Workspaces"];
export type Workspace = components["schemas"]["WorkspaceView"];
export type Shares = Workspace["shares"];
export type Neighbour = components["schemas"]["Neighbour"];
export type Offer = components["schemas"]["Offer"];

/** While a press is missing somewhere the person looks from one screen to the other: ask often then. */
const SOON = 3_000;
const LATER = 20_000;
const open = (state: Workspace["state"]) => state === "invited" || state === "asks" || state === "asked";

export const useWorkspaces = ({ follow = true, enabled = true } = {}) =>
  useQuery({
    queryKey: keys.heinzel.workspaces,
    queryFn: () => unwrap(api.GET("/heinzel/workspaces")),
    enabled,
    refetchInterval: follow
      ? ({ state }) => (state.data?.connections.some((each) => open(each.state)) ? SOON : LATER)
      : false,
    ...(follow ? {} : { retry: false }),
  });

/** The Heinzels that live in the others; hz answers from what it heard last and waits for no network. */
export const useNeighbours = (enabled = true) =>
  useQuery({
    queryKey: keys.heinzel.neighbours,
    queryFn: async () => {
      const heard = await unwrap(api.GET("/heinzel/neighbours"));
      heardOf(heard.heinzels);
      return heard;
    },
    enabled,
    refetchInterval: LATER,
    select: ({ heinzels }) => heinzels,
  });

/** What stands now, whatever came of a press: a refused one too may mean that something is different. */
const again = (client: QueryClient) => client.invalidateQueries({ queryKey: keys.heinzel.workspaces });

export function useInvite() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (shares: Shares) => unwrap(api.POST("/heinzel/workspace-invite", { body: { shares } })),
    onSettled: () => again(client),
  });
}

export const useLookAtCode = () =>
  useMutation({
    mutationFn: (code: string) => unwrap(api.POST("/heinzel/workspace-code-read", { body: { code } })),
  });

export function useJoin() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (code: { code: string; shares: Shares }) => unwrap(api.POST("/heinzel/workspace-join", { body: code })),
    onSettled: () => again(client),
  });
}

/** The press names what the person saw: hz refuses it when that is something else by now. */
export function useAccept() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, shown }: Pick<Workspace, "id" | "shown">) =>
      unwrap(api.POST("/heinzel/workspace-accept", { body: { connection: id, shown } })),
    onSettled: () => again(client),
  });
}

export function useCut() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (connection: string) => unwrap(api.POST("/heinzel/workspace-cut", { body: { connection } })),
    onSettled: () => again(client),
  });
}

export function useRename() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => unwrap(api.POST("/heinzel/workspace-rename", { body: { name } })),
    onSettled: () => again(client),
  });
}

export type Together = "skills" | "heinzels";

/** It holds only while both sides have it on; hz refuses it for a workspace that gets only what is handed over. */
export function useAllow(connection: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (now: { what: Together; on: boolean }) =>
      unwrap(api.POST("/heinzel/workspace-allow", { body: { connection, ...now } })),
    onSettled: () => again(client),
  });
}

/** Hand a note or a Heinzel over to a workspace that gets only what is handed over, or stop doing so. */
export function useHandOver(connection: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (what: { kind: "note" | "heinzel"; what: string; on: boolean }) =>
      unwrap(api.POST("/heinzel/workspace-hand-over", { body: { connection, ...what } })),
    onSettled: () => again(client),
  });
}

/** The press that lets another workspace open the chats of this one, or ends that (ADR 0243); it names what was seen. */
export function useLetChats({ id, shown }: Pick<Workspace, "id" | "shown">) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (on: boolean) =>
      unwrap(api.POST("/heinzel/workspace-chats-let", { body: { connection: id, shown, on } })),
    onSettled: () => again(client),
  });
}

/** Whether the chats of another workspace open here; switched off, what still waits for it never goes. */
export function useShowChats(connection: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (on: boolean) => unwrap(api.POST("/heinzel/workspace-chats-show", { body: { connection, on } })),
    onSettled: async () => {
      await again(client);
      await client.invalidateQueries({ queryKey: keys.heinzel.neighbours });
    },
  });
}

const WAITING = 3_000;
/** What the person wrote to a Heinzel of another workspace that waits here until that one is there. */
export const useKept = (connection: string, heinzel: string) =>
  useQuery({
    queryKey: keys.heinzel.kept(connection, heinzel),
    queryFn: () => unwrap(api.GET("/heinzel/kept-messages", { params: { query: { connection, lives: heinzel } } })),
    enabled: connection !== "",
    refetchInterval: ({ state }) => (state.data?.messages.some((each) => !each.why) ? WAITING : LATER),
    select: ({ messages }) => messages,
  });

export function useDropKept(connection: string, heinzel: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (request_id: string) =>
      unwrap(api.POST("/heinzel/kept-message-drop", { body: { connection, request_id } })),
    onSettled: () => client.invalidateQueries({ queryKey: keys.heinzel.kept(connection, heinzel) }),
  });
}
