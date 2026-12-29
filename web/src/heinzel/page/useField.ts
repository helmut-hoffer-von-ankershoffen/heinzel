// A field that opens over something of a Heinzel: until the person types in it, it follows what stands, which the chat
// or another window may change meanwhile. So Done never sends a value from before that nobody here has typed.
import { useState } from "react";

export function useField(stands: string) {
  /** null: it is closed; `typed` null: nobody has typed in it. */
  const [open, setOpen] = useState<{ typed: string | null } | null>(null);
  return {
    open: open !== null,
    typed: open?.typed != null,
    text: open?.typed ?? stands,
    begin: () => setOpen({ typed: null }),
    type: (typed: string) => setOpen({ typed }),
    close: () => setOpen(null),
  };
}
