// The page's side of ADR 0170: publish `window.heinzelNativeContract` for the shells, and act on a chat link's
// fragment (`#chat=<slug>[&text=…]`) once per page load. A Heinzel is named by its id or the slug of its name; the
// chat opens like "Ask <Name>", and text is sent at once by the chat itself (never over the person's draft).
import { useEffect, useRef } from "react";
import { type MenuAction, requestMenuAction } from "@/about/menu";
import { useHeinzelSessions } from "@/api/queries";
import { queueDurableSend } from "@/chat/durableDraft";
import { useSearchParams } from "@/lib/address";
import { clearChatLink, OPEN_CHAT, requestComposerFocus } from "@/lib/chatIntent";
import { type ChatTarget, chatSlug, createContract, MAX_TEXT, parseChatLink, type Reason } from "./contract";

type Session = { session_id: string; name: string; state: string };

/** The Heinzel a target names, or why it can't be opened; no name is ever told for an unknown one. */
export function resolveHeinzel(sessions: Session[] | undefined, target: ChatTarget): string | Reason {
  if (!sessions) return "not-ready";
  const found = sessions.find(
    (session) => session.session_id === target.heinzel || chatSlug(session.name) === target.heinzel,
  );
  if (!found || (target.session && target.session !== found.session_id)) return "not-found";
  return found.state === "retired" ? "refused" : found.session_id;
}

export function useNativeContract() {
  const [, setParams] = useSearchParams();
  const sessions = useHeinzelSessions().data?.sessions as Session[] | undefined;
  const current = useRef(sessions);
  current.current = sessions;
  const open = useRef<(id: string) => void>(() => undefined);
  open.current = (id: string) => {
    setParams((params) => {
      const next = new URLSearchParams(params);
      clearChatLink(next);
      next.set("chat", id);
      return next;
    });
    window.dispatchEvent(new Event(OPEN_CHAT));
    requestComposerFocus();
  };
  const contract = useRef(
    createContract({
      menu: (action) => {
        requestMenuAction(action as MenuAction);
        return true;
      },
      openChat: async (target) => {
        const id = resolveHeinzel(current.current, target);
        if (!id.startsWith("hz-")) return id as Reason;
        open.current(id);
        return true;
      },
      compose: async ({ text, ...target }) => {
        const id = resolveHeinzel(current.current, target);
        if (!id.startsWith("hz-")) return id as Reason;
        const queued = queueDurableSend(id, text, "link");
        if (queued === "failed") return "refused";
        open.current(id);
        return queued === "queued" ? true : "busy";
      },
    }),
  );
  useEffect(() => {
    const published = { versions: contract.current.versions, deliver: contract.current.deliver };
    Object.defineProperty(window, "heinzelNativeContract", { value: published, configurable: true });
    return () => {
      delete (window as Window & { heinzelNativeContract?: unknown }).heinzelNativeContract;
    };
  }, []);
  // A chat link acts once per page load, when the Heinzels are known; its fragment is cleared so a reload doesn't
  // send its text again.
  const linkDone = useRef(false);
  useEffect(() => {
    if (linkDone.current || !sessions) return;
    const link = parseChatLink(window.location.hash);
    if (!link) return;
    linkDone.current = true;
    window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
    const id = resolveHeinzel(sessions, link);
    if (!id.startsWith("hz-")) return;
    // Within the chat's limits: an over-long text is not sent, the chat only opens.
    if (link.text?.trim() && link.text.length <= MAX_TEXT) queueDurableSend(id, link.text, "link");
    open.current(id);
  }, [sessions]);
}
