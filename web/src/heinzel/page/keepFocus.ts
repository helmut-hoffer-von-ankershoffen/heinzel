/** A row went, and the button in it that had the focus: it goes to the first of these that is still there. */
export const keepFocus = (...places: (HTMLElement | null | undefined)[]) =>
  requestAnimationFrame(() => {
    if (document.activeElement === document.body) places.find((place) => place?.isConnected)?.focus();
  });
