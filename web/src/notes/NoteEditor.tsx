// Writing a note: its title, its tags and its text, with the links of other editors ([[Title]]) understood by hz.

import { Check, Paperclip, X } from "lucide-react";
import { useId, useLayoutEffect, useRef, useState } from "react";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { PickFile, putIn } from "./PickFile";
import { type Note, useSaveNote } from "./queries";

const FIELD = "w-full rounded-lg border border-border bg-input px-3 text-ui";

const tagsOf = (line: string) => [
  ...new Set(
    line
      .split(",")
      .map((tag) => tag.trim().replace(/^#/, ""))
      .filter(Boolean),
  ),
];

/** `note`: the one to change; without it a new one. `onDone`: with what was saved, or without when it was given up. */
export function NoteEditor({ note, onDone }: Readonly<{ note?: Note; onDone: (saved?: Note) => void }>) {
  const [title, setTitle] = useState(note?.row.title ?? "");
  const [tags, setTags] = useState(note?.row.tags.join(", ") ?? "");
  const [text, setText] = useState(note?.text ?? "");
  // The version that was opened: what somebody else writes meanwhile is not written over.
  const [version] = useState(note?.version);
  const save = useSaveNote();
  const id = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  const [picking, setPicking] = useState(false);
  // One writes on at the end of a note, and behind a file that was put in; a browser would begin at the very top.
  const [caret, setCaret] = useState(note ? { at: note.text.length } : null);
  useLayoutEffect(() => {
    if (caret) field.current?.setSelectionRange(caret.at, caret.at);
  }, [caret]);
  const store = () =>
    save.mutate(
      { title: title.trim(), tags: tagsOf(tags), text, ...(note && { note: note.row.note, version }) },
      { onSuccess: onDone },
    );
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (title.trim() && text.trim() && !save.isPending) store();
      }}
    >
      <label htmlFor={`${id}-title`} className="text-sm font-medium">
        {t("note.title")}
      </label>
      <input
        id={`${id}-title`}
        value={title}
        autoComplete="off"
        // biome-ignore lint/a11y/noAutofocus: the person has just pressed "New note" or "Edit"
        autoFocus={!note}
        onChange={(event) => setTitle(event.target.value)}
        className={`${FIELD} h-9 pointer-coarse:h-11`}
      />
      <div className="flex flex-wrap items-center justify-between gap-x-3">
        <label htmlFor={`${id}-text`} className="text-sm font-medium">
          {t("note.text")}
        </label>
        <PaneAction ghost icon={Paperclip} onClick={() => setPicking(true)}>
          {t("note.putFile")}
        </PaneAction>
      </div>
      <textarea
        ref={field}
        id={`${id}-text`}
        value={text}
        // biome-ignore lint/a11y/noAutofocus: as above
        autoFocus={!!note}
        onChange={(event) => setText(event.target.value)}
        className={`${FIELD} field-sizing-content min-h-48 py-2 leading-relaxed`}
      />
      <label htmlFor={`${id}-tags`} className="text-sm font-medium">
        {t("note.tagsField")}
      </label>
      <input
        id={`${id}-tags`}
        value={tags}
        autoComplete="off"
        autoCapitalize="none"
        onChange={(event) => setTags(event.target.value)}
        className={`${FIELD} h-9 pointer-coarse:h-11`}
      />
      {picking && (
        <PickFile
          note={note?.row.note ?? ""}
          opener={field}
          onClose={() => setPicking(false)}
          onPick={(file) => {
            const { selectionStart: from, selectionEnd: to } = field.current ?? { selectionStart: 0, selectionEnd: 0 };
            const now = putIn(text, from, to, file);
            setText(now.text);
            setCaret({ at: now.caret });
            setPicking(false);
          }}
        />
      )}
      {save.isError && (
        <p role="alert" className="text-sm">
          {t("notes.failed", { reason: reasonOf(save.error) })}
        </p>
      )}
      <PaneActions words="all">
        <PaneAction icon={Check} disabled={!title.trim() || !text.trim() || save.isPending} onClick={store}>
          {t(save.isPending ? "note.saving" : "note.save")}
        </PaneAction>
        <PaneAction icon={X} onClick={() => onDone()}>
          {t("notes.cancel")}
        </PaneAction>
      </PaneActions>
    </form>
  );
}
