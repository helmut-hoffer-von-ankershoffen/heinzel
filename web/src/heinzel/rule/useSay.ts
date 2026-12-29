// What is set by saying so: the beginning of the sentence stands in the chat's box, and the person writes it to its end.
import { prefillDurableDraft } from "@/chat/durableDraft";
import { t } from "@/i18n";
import { useOpenChat } from "@/lib/chatIntent";
import { spokenIn } from "./words";

/** `title`: the task it is about, or null for one that is not there yet. */
export function useSay(sessionId: string) {
  const openChat = useOpenChat();
  return (what: "trigger" | "schedule" | "change", title: string | null) => {
    const key = title === null ? "newTrigger" : what;
    prefillDurableDraft(sessionId, t(`rule.say.${key}.${spokenIn(title ?? "")}`, { title: title ?? "" }));
    openChat(sessionId);
  };
}
