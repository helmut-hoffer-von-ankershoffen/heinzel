// Who talks with whom, as hz counts it (ADR 0242), and what is drawn and listed from it.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { look } from "@/crew/ask";
import type { Address, CrewMessages } from "@/crew/types";
import { t } from "@/i18n";

type Last = { by: Address | null; at: string; text: string; message_id: string } | null;
export type NetHeinzel = Address & { gone: boolean; look: components["schemas"]["HeinzelAppearance"] | null };
export type Line = {
  one: Address;
  other: Address | null;
  topic: string;
  messages: number;
  last: string | null;
  follows: boolean;
};
export type CrewNet = {
  heinzels: NetHeinzel[];
  topics: { topic: string; messages: number }[];
  lines: Line[];
  left_out: number;
  missing: string[];
};
export type TopicsOf = {
  follows: { topic: string; since: string | null; at_once: boolean; alert: boolean; last: Last }[];
  writes: { topic: string; times: number; last: Last; followers: Address[] }[];
};

/** One end of a line. A Heinzel is its workspace and its id, a topic begins with "#". */
export const idOf = ({ workspace, heinzel }: Address) => `${workspace}/${heinzel}`;
export const topicId = (topic: string) => `#${topic}`;
export const endsOf = (line: Line): [string, string] => [
  idOf(line.one),
  line.other ? idOf(line.other) : topicId(line.topic),
];
export const lineId = (line: Line) => endsOf(line).join(">");
export const nameOn = ({ name, workspace, workspace_name: place }: Address) =>
  workspace ? t("crew.nameOn", { name, place: place || t("crew.elsewhere") }) : name;

/** `middle`: an id as above, or null for everybody. What stands around it is all its lines, and those among them. */
export function around({ lines }: CrewNet, middle: string | null): Line[] {
  if (middle === null) return lines;
  const near = new Set(
    lines
      .map(endsOf)
      .filter((ends) => ends.includes(middle))
      .flat(),
  );
  return lines.filter((line) => endsOf(line).every((end) => near.has(end)));
}

const missing = (error: unknown) => error instanceof ApiError && error.status === 404;

export function useCrewNet(days: number | null, middle: string | null, newest: string) {
  // One that lives here is asked for by itself, so that none of its lines is left out; else the whole net is searched.
  const session = middle?.startsWith("/") ? middle.slice(1) : null;
  const read = useQuery({
    queryKey: keys.heinzel.crewNet(days, session, newest),
    queryFn: () => look<CrewNet>("crew-net", { ...(days && { days }), ...(session && { session_id: session }) }),
    placeholderData: keepPreviousData,
    retry: false,
  });
  return { ...read, missing: missing(read.error) };
}

export const useCrewTalk = (line: Line, days: number | null, limit: number) =>
  useQuery({
    queryKey: keys.heinzel.crewTalk(lineId(line), days, limit),
    queryFn: () =>
      look<CrewMessages>("crew-talk", {
        one: line.one.heinzel,
        one_in: line.one.workspace,
        ...(line.other ? { other: line.other.heinzel, other_in: line.other.workspace } : { topic: line.topic }),
        ...(days && { days }),
        limit,
      }),
    placeholderData: keepPreviousData,
  });

export function useTopicsOf(sessionId: string) {
  const read = useQuery({
    queryKey: keys.heinzel.topics.of(sessionId),
    queryFn: () => look<TopicsOf>("topics-of", { session_id: sessionId }),
    retry: false,
  });
  return { ...read, missing: missing(read.error) };
}
