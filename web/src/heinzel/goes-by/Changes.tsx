// What a person can do about an instruction file they read: see what is different from the text that counted before, and
// say yes to it where it waits for that.
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { different } from "./different";
import { type Press, type Row, useFileText } from "./list";

type Props = {
  sessionId: string;
  name: string;
  row: Row;
  /** It opens with what is different. */
  opened: boolean;
  busy: boolean;
  onYes: (press: Press) => void;
};

export function Changes({ sessionId, name, row, opened, busy, onYes }: Readonly<Props>) {
  const read = useFileText(sessionId, row);
  const [open, setOpen] = useState(opened);
  const texts = read.data;
  const differs = Boolean(texts?.before) && texts?.before !== texts?.after;
  return (
    <>
      {differs && (
        <Button type="button" data-pane-action size="sm" aria-expanded={open} onClick={() => setOpen((was) => !was)}>
          {t(open ? "goesBy.seeLess" : "goesBy.see")}
        </Button>
      )}
      {row.state === "waits" && (
        // Exactly the text that is read here: hz refuses a yes to any other.
        <Button
          type="button"
          data-pane-action
          variant="solid"
          size="sm"
          disabled={busy}
          aria-label={t("goesBy.yesName", { file: row.path })}
          onClick={() => onYes({ do: "yes", folder: row.folder, path: row.path, digest: row.digest })}
        >
          {t("goesBy.yes")}
        </Button>
      )}
      {read.isError && (
        <p role="alert" className="text-xs">
          {t("goesBy.changesFailed")}
        </p>
      )}
      {open && differs && texts && (
        <div className="order-last flex w-full min-w-0 flex-col gap-1">
          <p className="text-muted-foreground text-xs">{t("goesBy.before", { name })}</p>
          <Different before={texts.before} after={texts.after} />
        </div>
      )}
    </>
  );
}

export function Different({ before, after }: Readonly<{ before: string; after: string }>) {
  return (
    <div data-file-changes="" className="flex min-w-0 flex-col overflow-hidden rounded-lg border border-border text-sm">
      {different(before, after).map((piece, at) => {
        if (piece.kind === "left-out")
          return (
            // biome-ignore lint/suspicious/noArrayIndexKey: the pieces are in the order of the text and never move
            <p key={at} aria-hidden className="px-3 text-muted-foreground">
              …
            </p>
          );
        const { kind, lines } = piece;
        const Tag = kind === "gone" ? "del" : kind === "new" ? "ins" : "div";
        return (
          <Tag
            // biome-ignore lint/suspicious/noArrayIndexKey: as above
            key={at}
            className={cn(
              "flex gap-2 px-3 py-1 no-underline",
              kind === "same" ? "text-muted-foreground" : "bg-muted font-medium",
            )}
          >
            <span aria-hidden className="w-3 shrink-0">
              {kind === "gone" ? "−" : kind === "new" ? "+" : ""}
            </span>
            {kind !== "same" && <span className="sr-only">{t(`goesBy.text.${kind}`)}</span>}
            <span className="min-w-0 whitespace-pre-wrap [overflow-wrap:anywhere]">{lines.join("\n") || " "}</span>
          </Tag>
        );
      })}
    </div>
  );
}
