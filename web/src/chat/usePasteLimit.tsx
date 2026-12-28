// A text field with a `maxLength` cuts a long paste at its end without a word. A paste that doesn't fit is left out
// whole instead, and one line says so.
import { type ClipboardEvent, useState } from "react";
import { t } from "@/i18n";

const number = new Intl.NumberFormat("en-GB");

/** `words`: what stands in the field. Once they change, the line has been read. */
export function usePasteLimit(most: number, words: string) {
  const [left, setLeft] = useState<{ count: number; words: string } | null>(null);
  return {
    /** True when the paste doesn't fit: nothing is pasted, and `line` says why. */
    refused(event: ClipboardEvent): boolean {
      const field = event.target as HTMLTextAreaElement;
      const pasted = event.clipboardData.getData?.("text/plain").replace(/\r\n?/g, "\n") ?? "";
      const length = field.value.length - (field.selectionEnd - field.selectionStart) + pasted.length;
      const over = pasted !== "" && length > most;
      setLeft(over ? { count: length, words } : null);
      if (over) event.preventDefault();
      return over;
    },
    line: left?.words === words && (
      <p role="alert" className="mt-2 text-sm">
        {t("add.tooLong", { count: number.format(left.count), most: number.format(most) })}
      </p>
    ),
  };
}
