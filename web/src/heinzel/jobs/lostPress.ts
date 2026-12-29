// The press on a card that hz has not answered yet, kept for this tab: when hz goes away under it, the page loads again,
// and the card stands there as if nobody had pressed. Then the card says that the press never reached hz.
const keyOf = (chat: string) => `hz.press.${chat}`;

function kept<T>(use: (area: Storage) => T): T | null {
  try {
    return use(sessionStorage);
  } catch {
    return null; // storage is blocked: the card stands there without a word, as before
  }
}

export const keepPress = (chat: string, ask: string): void => void kept((area) => area.setItem(keyOf(chat), ask));
export const forgetPress = (chat: string): void => void kept((area) => area.removeItem(keyOf(chat)));
/** The card that was pressed before this page was loaded, and never answered. */
export const lostPress = (chat: string): string | null => kept((area) => area.getItem(keyOf(chat)));
