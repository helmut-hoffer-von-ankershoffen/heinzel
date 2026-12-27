// The "@" of the message box: when its list is open, what a choice puts into the text, and how a sign goes with one
// Backspace. The field stays a plain text field, so that dictation, pasting and drafts see nothing but text.
import { type KeyboardEvent, lazy, type ReactNode, type RefObject, Suspense, useId, useRef, useState } from "react";
import type { SchemaPointRow } from "@/api/client";
import type { ListKeys } from "./AtList";
import { endOf, moved, type Sign, wordAt } from "./signs";

const loadList = () => import("./AtList");
const AtList = lazy(loadList);
const LIST_KEYS = new Set(["ArrowDown", "ArrowUp", "Enter", "Tab"]);

export type At = {
  /** Goes to the field. */
  field: {
    onSelect: () => void;
    onInput: () => void;
    onBlur: () => void;
    "aria-autocomplete": "list";
    "aria-controls": string | undefined;
    "aria-activedescendant": string | undefined;
  };
  /** A key in the field; true when it was one for the list or for a sign. */
  press: (event: KeyboardEvent<HTMLTextAreaElement>) => boolean;
  list: ReactNode;
};

export function useAt(
  sessionId: string,
  input: RefObject<HTMLTextAreaElement | null>,
  text: string,
  signs: Sign[],
  onSigns: (text: string, signs: Sign[]) => void,
): At {
  const id = useId();
  const [cursor, setCursor] = useState<number | null>(null);
  /** The "@" whose list the person closed. */
  const [closed, setClosed] = useState<number | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const hands = useRef<ListKeys | null>(null);
  /** The end of the blank that came with the last choice: one Backspace right after it takes both away. */
  const fresh = useRef(-1);
  const word = cursor === null ? null : wordAt(text, cursor, signs);
  const open = word !== null && word.at !== closed;

  const look = () => {
    const field = input.current;
    if (!field) return;
    const now = field.selectionStart === field.selectionEnd ? field.selectionStart : null;
    setCursor(now);
    if (closed !== null && field.value[closed] !== "@") setClosed(null);
  };

  const choose = (row: SchemaPointRow) => {
    const field = input.current;
    if (!field || !word) return;
    const before = field.value;
    const to = field.selectionStart;
    const added = `@${row.name}${/^\s/.test(before.slice(to)) ? "" : " "}`;
    field.focus({ preventScroll: true });
    field.setSelectionRange(word.at, to);
    // As if it was typed, so that the browser's own Undo knows of it; where a page can't do that, it is put there.
    if (!document.execCommand?.("insertText", false, added)) field.setRangeText(added, word.at, to, "end");
    const sign: Sign = { ref: row.ref, kind: row.kind, name: row.name, start: word.at };
    fresh.current = added.endsWith(" ") ? endOf(sign) + 1 : -1;
    onSigns(field.value, [...moved(before, field.value, signs), sign]);
    setCursor(field.selectionStart);
  };

  /** The whole sign is marked right before the browser deletes: then one press takes it, and Undo brings its text back. */
  const erase = (key: string) => {
    const field = input.current;
    if (!field || field.selectionStart !== field.selectionEnd) return;
    const here = field.selectionStart;
    const back = key === "Backspace";
    const sign = signs.find((each) => {
      const end = endOf(each);
      if (!back) return here >= each.start && here < end;
      return (here > each.start && here <= end) || (here === fresh.current && here === end + 1);
    });
    if (sign) field.setSelectionRange(sign.start, Math.max(back ? here : 0, endOf(sign)));
  };

  return {
    field: {
      onSelect: look,
      onInput: look, // dictated and pasted words come without a key, and React tells of the cursor only with the next
      onBlur: () => setCursor(null),
      "aria-autocomplete": "list",
      "aria-controls": open ? id : undefined,
      "aria-activedescendant": (open && active) || undefined,
    },
    press: (event) => {
      if (event.key === "@") void loadList();
      if (event.nativeEvent.isComposing) return false;
      const plain = !event.metaKey && !event.ctrlKey && !event.altKey;
      if (plain && !event.shiftKey && open && LIST_KEYS.has(event.key) && hands.current?.press(event.key)) {
        event.preventDefault();
        return true;
      }
      if (plain && (event.key === "Backspace" || event.key === "Delete")) erase(event.key);
      if (event.key.length === 1 || event.key === "Backspace") fresh.current = -1;
      return false;
    },
    list: open && (
      <Suspense fallback={null}>
        <AtList
          sessionId={sessionId}
          words={word.words.trimEnd()}
          id={id}
          field={input}
          hands={hands}
          onChoose={choose}
          onClose={() => setClosed(word.at)}
          onActive={setActive}
        />
      </Suspense>
    ),
  };
}
