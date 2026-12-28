const FRAMES = 10;

/**
 * A row went, and the button in it that had the focus: it goes to the first of these that is still there. On a busy
 * computer the button goes a few frames later than the call, so it looks again before it gives up.
 */
export const keepFocus = (...places: (HTMLElement | null | undefined)[]) => {
  const look = (left: number) =>
    requestAnimationFrame(() => {
      if (document.activeElement === document.body) places.find((place) => place?.isConnected)?.focus();
      else if (left > 1) look(left - 1);
    });
  look(FRAMES);
};
