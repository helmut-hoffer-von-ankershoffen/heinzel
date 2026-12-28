import { broughtIntoView } from "@/lib/stayAtEnd";

/** The conversation's own scroll area. */
export const CONVERSATION = "data-conversation";
const ROOM = 12;

/**
 * Scroll something that opened in the conversation into view, as little as it takes, its beginning first. Not
 * `scrollIntoView`: on a phone that also scrolls the page under the pane, which pushes the composer below the screen.
 */
export function showInChat(part: HTMLElement | null) {
  const box = part?.closest<HTMLElement>(`[${CONVERSATION}]`);
  if (!part || !box) return;
  const [shown, room] = [part.getBoundingClientRect(), box.getBoundingClientRect()];
  const above = shown.top - room.top - ROOM;
  const below = shown.bottom - room.bottom + ROOM;
  if (above < 0) box.scrollTop += above;
  else if (below > 0) box.scrollTop += Math.min(below, above);
  else return;
  broughtIntoView(box);
}
