// One thing its AI has before it, word for word; read only once somebody opens it.
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaContextText } from "@/api/schema";
import { type MessageKey, t } from "@/i18n";
import { displayName } from "@/layout/settingsSections";

export type ContextText = SchemaContextText;
/** Whose text it is: of the next question, or of the answer with this turn. `newest`: the newest message of the chat. */
export type Source = { sessionId: string; name: string; turnId: string | null; newest: string };

export const useContextText = ({ sessionId, turnId, newest }: Source, ref: string) =>
  useQuery({
    queryKey: keys.heinzel.room.text(sessionId, turnId ?? newest, ref),
    queryFn: () =>
      unwrap(
        api.GET("/heinzel/context-text", {
          params: { query: { session_id: sessionId, ref, ...(turnId ? { turn_id: turnId } : {}) } },
        }),
      ),
    retry: false,
  });

/** What it is called: its own name, or what it is. */
export const titleOf = ({ what, name }: Pick<ContextText, "what" | "name">, heinzel: string): string =>
  (name && (what === "mcp-server" ? displayName(name) : name)) || t(`room.what.${what}`, { name: heinzel });

/** Where it comes from, in one sentence. */
export function sourceOf({ what, place, ref }: ContextText, heinzel: string): string {
  if (what === "tool") {
    if (place === "hz") return t("reading.from.hzTool");
    if (place === "answer") return t("reading.from.answer-form");
    return t("reading.from.tool", { place: displayName(place ?? "") });
  }
  if (ref.startsWith("call:")) return t("reading.from.call");
  return t(`reading.from.${what}`, { name: heinzel, place: place ?? "" });
}

/** What a reader must know about how true to the letter it is; nothing where it is exactly what the AI got. */
export function keptWords({ kept, on_demand, what }: ContextText, turnId: string | null, heinzel: string): string[] {
  const says: MessageKey[] = [];
  if (on_demand) says.push("reading.onDemand");
  if (kept === "words")
    says.push(
      what === "file" ? "reading.kept.file" : what === "instructions" ? "reading.kept.part" : "reading.kept.words",
    );
  else if (kept === "today") says.push(turnId ? "reading.kept.today" : "reading.kept.now");
  else if (kept === "expired") says.push("reading.kept.expired");
  else if (kept === "no") says.push(what === "file" ? "reading.kept.noWords" : "reading.kept.no");
  return says.map((key) => t(key, { name: heinzel }));
}
