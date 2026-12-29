// A file of the shared folder into a note that is being written: its newest files, or what a name finds (ADR 0266).
import { type RefObject, useDeferredValue, useState } from "react";
import { Sheet } from "@/chat/add/Sheet";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { FileSign } from "./NoteFiles";
import { type FileToLink, useFilesToLink } from "./queries";

/** The text with the file in the place of what is marked, and where one writes on; a picture has a line of its own. */
export function putIn(text: string, from: number, to: number, { link, picture }: FileToLink) {
  const [before, after] = [text.slice(0, from), text.slice(to)];
  const lead = picture && before && !before.endsWith("\n") ? "\n\n" : "";
  const trail = picture && !after.startsWith("\n") ? "\n\n" : "";
  return { text: before + lead + link + trail + after, caret: from + lead.length + link.length + trail.length };
}

type PickFileProps = {
  /** The note it is for; empty for a new one. */
  note: string;
  opener: RefObject<HTMLElement | null>;
  onPick: (file: FileToLink) => void;
  onClose: () => void;
};

export function PickFile({ note, opener, onPick, onClose }: Readonly<PickFileProps>) {
  const [words, setWords] = useState("");
  const asked = useDeferredValue(words.trim());
  const found = useFilesToLink(asked, note);
  const files = found.data?.files ?? [];
  const none = found.data && !found.data.more && files.length === 0;
  return (
    <Sheet title={t("note.putFile")} line={t("note.putFile.how")} opener={opener} onClose={onClose}>
      <input
        type="search"
        value={words}
        autoComplete="off"
        aria-label={t("note.putFile.search")}
        placeholder={t("note.putFile.search")}
        onChange={(event) => setWords(event.target.value)}
        className="h-9 w-full shrink-0 rounded-lg border border-border bg-input px-3 text-ui pointer-coarse:h-11"
      />
      {found.isError && (
        <p role="alert" className="p-1">
          {t("notes.failed", { reason: reasonOf(found.error) })}
        </p>
      )}
      {none && (
        <p role="status" className="p-1 text-muted-foreground">
          {t(asked ? "note.putFile.noneFound" : "note.putFile.none")}
        </p>
      )}
      <ul aria-label={t("note.putFile.list")} className="min-h-0 overflow-y-auto">
        {files.map((file) => (
          <li key={file.path}>
            <Button
              type="button"
              variant="ghost"
              onClick={() => onPick(file)}
              className="h-auto min-h-11 w-full justify-start gap-2 px-2 py-1.5 text-left"
            >
              <FileSign path={file.path} className="size-5" />
              <span className="min-w-0 flex-1">
                <span className="block truncate">{file.name}</span>
                {file.folder && (
                  <span className="block truncate font-normal text-muted-foreground text-xs">{file.folder}</span>
                )}
              </span>
            </Button>
          </li>
        ))}
      </ul>
    </Sheet>
  );
}
