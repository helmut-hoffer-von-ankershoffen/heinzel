// The rows of a chat that nothing can change any more: older than the last answer, and without a button of their own.
// Each letter in the field and each step of an answer draws the chat again; these keep what was drawn for them.
import { type ReactNode, useRef } from "react";

type Kept = { of: readonly unknown[]; row: ReactNode };

/** Gives the row drawn before for `message` while `of`, all it shows beside the message itself, is as it was. */
export function useSettledRows() {
  const rows = useRef(new WeakMap<object, Kept>());
  return (message: object, of: readonly unknown[], row: ReactNode): ReactNode => {
    const kept = rows.current.get(message);
    if (kept?.of.length === of.length && kept.of.every((one, at) => Object.is(one, of[at]))) return kept.row;
    rows.current.set(message, { of, row });
    return row;
  };
}
