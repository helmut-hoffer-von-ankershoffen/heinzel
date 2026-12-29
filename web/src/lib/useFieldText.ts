import { useEffect, useRef, useState } from "react";

/**
 * The text of a field that is saved when it is left. It follows a value that was changed elsewhere, in another window or
 * browser, unless somebody is typing something else into it: `[text, type, saved, back]`.
 */
export function useFieldText(value: string) {
  const [text, setText] = useState(value);
  /** What the field had when nobody was typing; what stands in it is typed as long as it is something else. */
  const stood = useRef(value);
  useEffect(() => {
    const was = stood.current;
    stood.current = value;
    setText((now) => (now === was ? value : now));
  }, [value]);
  return {
    text,
    type: setText,
    /** It is handed over: what hz makes of it stands here next. */
    saved: () => {
      stood.current = text;
    },
    /** The value that counts, instead of what was typed. */
    back: () => {
      stood.current = value;
      setText(value);
    },
  };
}
