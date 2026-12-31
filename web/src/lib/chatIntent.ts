// Deliberate chat entry points select the shared workspace before focusing its retained composer.
import { type RefObject, useCallback, useEffect } from "react";
import { flushSync } from "react-dom";
import { useNewestParams, useSearchParams } from "@/lib/address";
import { cursorToEnd } from "./growingField";

export const OPEN_CHAT = "hz:open-chat";
export const OPEN_NEW_CHAT = "hz:open-new-chat";
const FOCUS_COMPOSER = "hz:focus-composer";
/** How long a New Chat waits for the chat it opens to mount and load before its focus request lapses. */
const FOCUS_WINDOW_MS = 5000;
let focusUntil = 0;

/** Ask the chat's composer (or the first start's name field) for focus, now or once it mounts and is ready. */
export function requestComposerFocus() {
  focusUntil = Date.now() + FOCUS_WINDOW_MS;
  window.dispatchEvent(new Event(FOCUS_COMPOSER));
}

/**
 * Focus `ref` when New Chat asks for it: at once when it is mounted and `ready`, else when it mounts or becomes ready
 * within the request's window. A field that mounts takes the request; one already shown keeps it open for the chat
 * that replaces it (New Chat from a linked Heinzel's chat opens the default one), until the person writes in it: then
 * the next chat takes no focus from where they are.
 */
export function useComposerFocus(ref: RefObject<HTMLInputElement | HTMLTextAreaElement | null>, ready: boolean) {
  useEffect(() => {
    if (!ready) return;
    const focus = () => {
      if (Date.now() >= focusUntil || !ref.current) return false;
      ref.current.focus();
      cursorToEnd(ref.current); // a kept draft, or what "Ask <Name>" put there: one writes on after it
      return true;
    };
    const written = () => {
      focusUntil = 0;
    };
    if (focus()) focusUntil = 0;
    const field = ref.current;
    field?.addEventListener("input", written);
    window.addEventListener(FOCUS_COMPOSER, focus);
    return () => {
      field?.removeEventListener("input", written);
      window.removeEventListener(FOCUS_COMPOSER, focus);
    };
  }, [ref, ready]);
}

/** A Heinzel's chat (`?chat=hz-<ULID>`); every chat in the app is with a Heinzel (ADR 0157). */
export const isDurableSession = (id: string) => /^hz-[0-9A-HJKMNP-TV-Z]{26}$/.test(id);

/** Leave the linked personal conversation and any nested chat. */
export function clearChatLink(params: URLSearchParams) {
  for (const key of [
    "chat",
    "agent-chat",
    "approval-chat",
    "approval-request",
    "agent-open-request",
    "contract-chat",
    "schedule-chat",
    "schedule-request",
    "notification-chat",
    "connected-chat",
  ])
    params.delete(key);
}

/** Open one Heinzel's chat and put the cursor into its box: what a press on "Ask <Name>" or a sent first message does. */
export function useOpenChat() {
  const [, setParams] = useSearchParams();
  const newest = useNewestParams();
  return useCallback(
    (id: string) => {
      const next = newest();
      clearChatLink(next);
      next.set("chat", id);
      next.delete("create"); // who was being made is there now, or somebody else is talked to
      // The same link again would be a navigation, and one takes back the scroll to the chat.
      // At once, like the chat below: an address read later would bring back a chat somebody has just left.
      if (next.toString() !== newest().toString()) setParams(next, { flushSync: true });
      // Shown at once: a hidden box takes no focus, and a phone opens its keyboard only within the press.
      flushSync(() => window.dispatchEvent(new Event(OPEN_CHAT)));
      requestComposerFocus();
    },
    [newest, setParams],
  );
}

/** The box for a new Heinzel on their page (`?create=1`), keeping the linked personal conversation (`?chat=`). */
export function createDraftPath(current: URLSearchParams) {
  const next = new URLSearchParams();
  const chat = current.get("chat");
  if (chat) next.set("chat", chat);
  next.set("create", "1");
  return `/heinzel?${next}`;
}
