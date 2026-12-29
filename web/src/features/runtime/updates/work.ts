// Draft owners register preparation; an update cannot assume that replacing the page preserves unsaved work.
const owners = new Set<() => void>();

export function registerUpdatePreparation(prepare: () => void): () => void {
  owners.add(prepare);
  return () => owners.delete(prepare);
}

/** Save every registered draft so that a restart or a reload of the page keeps it; nothing is refused here. */
export function saveOpenWork(): void {
  for (const prepare of owners) prepare();
}

/** Whether a dialog, alert or terminal is open; the dialog that shows an update's own steps is not open work. */
export function workOnScreen(): boolean {
  return document.querySelector('[role="dialog"]:not([data-operation]),[role="alertdialog"],.xterm') !== null;
}

export function preserveUpdateWork(): void {
  if (workOnScreen()) throw new Error("Close the terminal or editor before updating; its open work will stay here.");
  for (const prepare of owners) prepare();
}

// Things that hold off reloading the page after an automatic update (ADR 0116): unsent text in a composer, or a chat
// turn that is still running. The page reloads once none holds. "words": a person's own that they have not sent or saved.
type Hold = () => boolean | "words";
const holds = new Set<Hold>();

export function registerReloadHold(holding: Hold): () => void {
  holds.add(holding);
  return () => holds.delete(holding);
}

export function reloadHeld(): boolean {
  for (const holding of holds) if (holding()) return true;
  return false;
}

/** Whether words of the person hold it, which no answer of a Heinzel ends. */
export function wordsHoldReload(): boolean {
  return [...holds].some((holding) => holding() === "words");
}

// What else a restart of the whole desktop app would cut short, though a reload of the page would not wait for it:
// sound that plays. Its owner registers it.
const uses = new Set<() => boolean>();

export function registerAppUse(using: () => boolean): () => void {
  uses.add(using);
  return () => uses.delete(using);
}

export function appInUse(): boolean {
  for (const using of uses) if (using()) return true;
  return false;
}
