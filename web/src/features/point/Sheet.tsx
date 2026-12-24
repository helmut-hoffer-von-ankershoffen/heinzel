// What the person writes about the element they chose: its picture to draw on, one field, Wish or Bug, and everything
// that goes along, to read before it is sent. Closing it keeps the draft; an error keeps it too.
import { Bug, ImagePlus, Lightbulb, ListChecks, Loader2, MousePointerClick, Send, X } from "lucide-react";
import { useId, useRef } from "react";
import { createPortal } from "react-dom";
import { useInfo } from "@/api/queries";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented";
import { shownVersion, t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { Markup } from "./Markup";
import { changeDraft, type Draft, setPoint } from "./store";

/** The server takes this many characters. */
const TEXT_LENGTH = 8000;

export function Sheet({
  draft,
  sending,
  error,
  onAgain,
  onClose,
  onSend,
  onList,
}: Readonly<{
  draft: Draft;
  sending: boolean;
  error: string | null;
  onAgain: () => void;
  onClose: () => void;
  onSend: () => void;
  onList: () => void;
}>) {
  const titleId = useId();
  const fieldId = useId();
  const box = useRef<HTMLDivElement>(null);
  const version = useInfo().data?.version;
  usePaneFocus({ open: true, pane: box, onClose });
  const { picture, bare, place } = draft;
  const taken = typeof picture === "object" && !bare ? picture : null;
  const along = [
    ["point.along.page", place.page],
    ["point.along.element", place.element],
    ["point.along.version", version ? shownVersion(version) : ""],
    ["point.along.window", place.window],
    ["point.along.theme", t(`point.theme.${place.theme}`)],
    ["point.along.picture", t(taken ? "point.along.picture.yes" : "point.along.picture.no")],
  ] as const;
  const ready = draft.text.trim() !== "" && picture !== "taking" && !sending;
  return createPortal(
    // biome-ignore lint/a11y/noStaticElementInteractions: a click on the backdrop closes it; Escape and the close button do for keyboards
    <div
      data-point="sheet"
      className="viewport-overlay fixed z-(--layer-modal) flex items-center justify-center bg-black/50 max-sm:items-end"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="flex max-h-full w-[min(34rem,100%)] flex-col overflow-hidden rounded-xl border border-border bg-popover shadow-2xl"
      >
        <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border pr-2 pl-4">
          <h2 id={titleId} className="min-w-0 truncate text-ui font-medium">
            {t("point.start")}
          </h2>
          <div data-pane-chrome="" className="ml-auto flex">
            <PaneAction ghost icon={ListChecks} disabled={sending} onClick={onList}>
              {t("point.list")}
            </PaneAction>
            <PaneAction ghost icon={X} onClick={onClose}>
              {t("point.close")}
            </PaneAction>
          </div>
        </header>
        <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-4">
          {picture === "taking" ? (
            <p role="status" className="flex h-32 items-center justify-center gap-2 text-sm text-muted-foreground">
              <Loader2 aria-hidden className="size-4 motion-safe:animate-spin" />
              {t("point.taking")}
            </p>
          ) : taken ? (
            <Markup
              picture={taken}
              name={place.element}
              marks={draft.marks}
              onMarks={(marks) => changeDraft({ marks })}
              onRemove={() => changeDraft({ bare: true })}
            />
          ) : (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <p className="min-w-0 flex-1">
                {t(
                  picture === "failed"
                    ? "point.picture.failed"
                    : picture === "lost"
                      ? "point.picture.lost"
                      : "point.picture.none",
                )}
              </p>
              {typeof picture === "object" && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="shrink-0 pointer-coarse:h-11"
                  onClick={() => changeDraft({ bare: false })}
                >
                  <ImagePlus aria-hidden />
                  {t("point.picture.back")}
                </Button>
              )}
            </div>
          )}
          <div>
            <label htmlFor={fieldId} className="mb-1 block text-sm font-medium">
              {t("point.text")}
            </label>
            <textarea
              id={fieldId}
              // biome-ignore lint/a11y/noAutofocus: the sheet opens on the person's request to write in this field
              autoFocus
              rows={3}
              maxLength={TEXT_LENGTH}
              value={draft.text}
              onChange={(event) => changeDraft({ text: event.target.value })}
              onKeyDown={(event) => {
                if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && ready) onSend();
              }}
              className="block w-full resize-y rounded-lg border border-border bg-input px-3 py-2 text-base outline-none focus:border-muted-foreground/50 sm:text-sm pointer-coarse:text-base"
            />
          </div>
          <SegmentedControl
            legend={t("point.kind")}
            segments={[
              { value: "wish", label: t("point.wish"), icon: Lightbulb },
              { value: "bug", label: t("point.bug"), icon: Bug },
            ]}
            value={draft.kind}
            selectOnArrow
            onSelect={(kind) => changeDraft({ kind })}
          />
          <details className="text-sm">
            <summary className="cursor-pointer rounded py-1 text-muted-foreground pointer-coarse:py-3">
              {t("point.along")}
            </summary>
            <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
              {along.map(
                ([key, value]) =>
                  value && (
                    <div key={key} className="contents">
                      <dt className="text-muted-foreground">{t(key)}</dt>
                      <dd className="min-w-0 break-words">{value}</dd>
                    </div>
                  ),
              )}
            </dl>
            <p className="mt-2 text-muted-foreground">{t("point.along.where")}</p>
          </details>
          {error && (
            <p role="alert" className="text-sm text-bad">
              {t("point.failed", { error })}
            </p>
          )}
        </div>
        <PaneActions align="end" words="all" className="mt-0 shrink-0 p-3">
          <PaneAction key="again" icon={MousePointerClick} disabled={sending} onClick={onAgain}>
            {t("point.again")}
          </PaneAction>
          <PaneAction key="send" icon={Send} primary disabled={!ready} spinning={sending} onClick={onSend}>
            {t(sending ? "point.sending" : "point.send")}
          </PaneAction>
        </PaneActions>
      </div>
    </div>,
    document.body,
  );
}

/** Closing keeps the draft; the next start opens it again. */
export const closeSheet = () => setPoint({ stage: "off", error: null });
