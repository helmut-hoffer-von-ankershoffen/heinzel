// One instruction file, word for word as it is now, and what is different from the text that counted before. It takes
// the place of the list; Back leads to the row one came from.
import { ArrowLeft } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { NotYet } from "@/chat/inside/Block";
import { toTop } from "@/chat/inside/holdPlace";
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
  changes: boolean;
  onBack: () => void;
  onYes: (press: Press) => void;
};

export function FileText({ sessionId, name, row, changes, onBack, onYes }: Readonly<Props>) {
  const read = useFileText(sessionId, row);
  const [compare, setCompare] = useState(changes);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (heading.current) toTop(heading.current);
    heading.current?.focus({ preventScroll: true });
  }, []);
  const text = read.data;
  const canCompare = Boolean(text?.before);
  const compared = compare && canCompare;
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: Escape leads back like the button above
    <div
      className="flex min-w-0 flex-col gap-3 text-sm"
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.stopPropagation();
        onBack();
      }}
    >
      <Button type="button" variant="ghost" className="-ml-2 min-h-11 self-start" onClick={onBack}>
        <ArrowLeft aria-hidden />
        {t("goesBy.back")}
      </Button>
      <h3 ref={heading} tabIndex={-1} className="font-medium outline-none [overflow-wrap:anywhere]">
        {row.folder_name}/{row.path}
      </h3>
      {text ? (
        <>
          <p className="text-muted-foreground text-xs">
            {compared
              ? t(text.before === text.after ? "goesBy.text.same" : "goesBy.text.before", { name })
              : t("goesBy.text.now")}
          </p>
          <div className="flex flex-wrap gap-2 empty:hidden">
            {canCompare && text.before !== text.after && (
              <Button type="button" variant="outline" className="min-h-11" onClick={() => setCompare(!compared)}>
                {t(compared ? "goesBy.text.whole" : "goesBy.see")}
              </Button>
            )}
            {text.waits && (
              // Exactly the text that is on the screen: hz refuses a yes to any other.
              <Button
                type="button"
                className="min-h-11"
                aria-label={t("goesBy.yesName", { file: row.path })}
                onClick={() => onYes({ do: "yes", folder: row.folder, path: row.path, digest: text.digest })}
              >
                {t("goesBy.yes")}
              </Button>
            )}
          </div>
          {compared ? <Different before={text.before} after={text.after} /> : <Words>{text.after}</Words>}
        </>
      ) : (
        <NotYet read={read} failed={t("goesBy.text.failed")} />
      )}
    </div>
  );
}

const Words = ({ children }: { children: string }) => (
  <p data-file-text="" className="whitespace-pre-wrap [overflow-wrap:anywhere]">
    {children}
  </p>
);

function Different({ before, after }: Readonly<{ before: string; after: string }>) {
  return (
    <div data-file-changes="" className="flex min-w-0 flex-col overflow-hidden rounded-lg border border-border">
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
            <span aria-hidden className="w-3 shrink-0 tabular-nums">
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
