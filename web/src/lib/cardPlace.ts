// A card of Today that goes takes the keyboard's place with it: the focus would lie on nothing, and Tab would start at
// the top again. It goes to the card that moves into its place, else the one before it, else the page.

const FOCUSABLE = 'button:not([disabled]), a[href], input:not([disabled]), textarea:not([disabled]), [tabindex="0"]';

/** A key still held down from the last press does nothing until it is let go: else a held Enter closes card after card. */
function waitForKeyUp(): void {
  const swallow = (event: KeyboardEvent) => {
    if (event.repeat) event.preventDefault();
    else done();
  };
  const done = () => {
    document.removeEventListener("keydown", swallow, true);
    document.removeEventListener("keyup", done, true);
  };
  document.addEventListener("keydown", swallow, true);
  document.addEventListener("keyup", done, true);
}

/** Call it before the focused card is taken away. A card that stays keeps the focus it has. */
export function holdCardPlace(): void {
  const card = document.activeElement?.closest("li");
  const list = card?.parentElement;
  if (!card || !list) return;
  const cards = [...list.children];
  const at = cards.indexOf(card);
  const neighbours = [...cards.slice(at + 1), ...cards.slice(0, at).reverse()];
  const gone = new MutationObserver(() => {
    if (card.isConnected) return;
    gone.disconnect();
    // The person has moved on by now: leave them there.
    if (document.activeElement && document.activeElement !== document.body) return;
    const next = neighbours.flatMap((other) =>
      other.isConnected ? [...other.querySelectorAll<HTMLElement>(FOCUSABLE)].slice(0, 1) : [],
    )[0];
    waitForKeyUp();
    (next ?? document.getElementById("content"))?.focus();
  });
  gone.observe(list, { childList: true });
}
