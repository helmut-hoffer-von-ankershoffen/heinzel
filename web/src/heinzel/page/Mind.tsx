// "What Helmi remembers": what the Heinzel has written about itself and its person, a line for each part. A press
// opens it to read and to change. Nothing stands here before it has written something.
import { Check, ChevronDown, NotebookPen, PencilLine, X } from "lucide-react";
import { type FormEvent, type RefObject, useEffect, useId, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useUnsaved } from "@/chat/inside/unsaved";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Prose } from "@/components/Prose";
import { StableTextarea } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { registerReloadHold } from "@/features/runtime/updates/work";
import { seen } from "@/heinzel/jobs/words";
import { type Mind as Kept, linkedText, type Part, partsOf, useMind, useSavePart } from "@/heinzel/mind";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";
import { fileWords } from "@/notes/fileLinks";
import { keepFocus } from "./keepFocus";
import { Line } from "./Line";

/** hz's own headings speak as the Heinzel; the page speaks of it. Only these can be changed here. */
const OWN = {
  "What I know about you": "page.mind.you",
  "What I learned": "page.mind.learned",
  "Who I work with": "page.mind.others",
} as const;
/** Only this Heinzel hears it; what the person wants of all of them stands in their profile. */
const ABOUT_YOU: keyof typeof OWN = "What I know about you";
const wordsOf = (heading: string) => (heading in OWN ? OWN[heading as keyof typeof OWN] : null);

/** The beginning in one line, without the signs of Markdown. */
const beginning = (text: string) =>
  seen(
    fileWords(text)
      .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/^[\s>#*+-]+/gm, "")
      .replace(/[*_`]/g, "")
      .split("\n")
      .filter(Boolean)
      .join(" · ")
      .slice(0, 200),
  );

/** As in its chat. Where a stranger's words may be among them nothing leads into hz, and nothing can be run. */
const Words = ({ kept, text }: { kept: Kept; text: string }) => (
  <Prose small={kept.row.mark.strangers} className="[&>:first-child]:mt-0 [&>:last-child]:mb-0">
    {linkedText(text, kept.links_to)}
  </Prose>
);

type PartProps = {
  sessionId: string;
  name: string;
  part: Part;
  title: string;
  kept: Kept;
  /** The part went, and its row with it. */
  onEmptied: () => void;
};

function Editor(props: PartProps & { opener: RefObject<HTMLElement | null>; onClose: () => void }) {
  const { sessionId, name, part, title, kept, opener, onClose, onEmptied } = props;
  const [words, setWords] = useState(part.text);
  useUnsaved(words !== part.text);
  /** What the person saw when they began; after a refusal it is what is shown beside their words. */
  const before = useRef(part.text);
  const save = useSavePart(sessionId);
  const form = useRef<HTMLFormElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  usePaneFocus({ open: true, pane: form, opener, onClose, into: "none" });
  useEffect(() => field.current?.focus(), []);
  useEffect(() => registerReloadHold(() => words !== part.text && "words"), [words, part.text]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (save.isPending) return;
    if (save.isError) before.current = part.text;
    // Not `onSuccess` of `mutate`: with its last word the part's line, and this field in it, can be gone before that runs.
    save.mutateAsync({ heading: part.heading, text: words.trim(), before: before.current }).then(
      () => {
        onClose();
        if (!words.trim()) onEmptied();
      },
      () => {}, // `isError` says it.
    );
  };
  return (
    <form ref={form} onSubmit={submit} className="flex flex-col gap-3">
      <StableTextarea
        ref={field}
        aria-label={title}
        value={words}
        rows={4}
        grows
        onValue={setWords}
        className="w-full resize-none rounded-lg border border-border bg-input px-3 py-2.5 text-base"
      />
      {save.isError && (
        <div className="flex flex-col gap-2">
          <p role="alert">{reasonOf(save.error)}</p>
          {part.text !== before.current && (
            <>
              <p className="text-foreground/80">{t("page.mind.now", { name })}</p>
              <Words kept={kept} text={part.text} />
            </>
          )}
        </div>
      )}
      <PaneActions align="end" words="all" className="mt-0">
        <PaneAction icon={X} onClick={onClose}>
          {t("page.cancel")}
        </PaneAction>
        <PaneAction icon={Check} primary type="submit" disabled={save.isPending}>
          {t("page.save")}
        </PaneAction>
      </PaneActions>
    </form>
  );
}

/** Whose ears this is for, and the way to what all of them hear. */
function OnlyThisOne({ name }: Readonly<{ name: string }>) {
  const navigate = useNavigate();
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
      <p className="text-foreground/80">{t("mine.only", { name })}</p>
      <Button type="button" className="min-h-11" onClick={() => navigate("/profile")}>
        {t("nav.profile")}
      </Button>
    </div>
  );
}

function Row(props: PartProps) {
  const { name, part, title, kept } = props;
  const id = useId();
  const [open, setOpen] = useState(false);
  const [writing, setWriting] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  return (
    <li>
      <Button
        type="button"
        variant="ghost"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => {
          setOpen(!open);
          setWriting(false);
        }}
        className="h-auto min-h-12 w-full justify-start gap-3 rounded-none px-3 py-2 text-left text-sm font-normal whitespace-normal @lg:text-base"
      >
        <span className="min-w-0 flex-1">
          <span className="block font-medium">{title}</span>
          {!open && <span className="block truncate text-foreground/80">{beginning(part.text)}</span>}
        </span>
        <ChevronDown aria-hidden className={cn("size-4 text-muted-foreground", open && "rotate-180")} />
      </Button>
      <div ref={box} id={id} hidden={!open} className="flex flex-col items-start gap-3 px-3 pt-1 pb-4">
        {open && !writing && (
          <>
            <Words kept={kept} text={part.text} />
            {wordsOf(part.heading) && (
              <Button type="button" className="min-h-11" onClick={() => setWriting(true)}>
                <PencilLine aria-hidden />
                {t("page.mind.change")}
              </Button>
            )}
            {part.heading === ABOUT_YOU && <OnlyThisOne name={name} />}
          </>
        )}
        {open && writing && (
          <div className="w-full">
            <Editor {...props} opener={box} onClose={() => setWriting(false)} />
          </div>
        )}
      </div>
    </li>
  );
}

/** One line, and behind it a line for each part. */
export function Mind({
  sessionId,
  name,
  back,
}: {
  sessionId: string;
  name: string;
  /** Where the focus goes once nothing is left of it. */
  back?: RefObject<HTMLElement | null>;
}) {
  const top = useRef<HTMLDivElement>(null);
  const kept = useMind(sessionId).data;
  const parts = kept ? partsOf(kept) : [];
  if (!kept || parts.length === 0) return null;
  return (
    <Line sign={<NotebookPen aria-hidden />} says={t("page.mind", { name })}>
      <div ref={top} tabIndex={-1} className="flex flex-col gap-3 outline-none">
        {kept.row.mark.strangers && <p className="text-sm text-warn @lg:text-base">{t("page.mind.strangers")}</p>}
        <ul className="flex flex-col divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
          {parts.map((part) => {
            const words = wordsOf(part.heading);
            return (
              <Row
                key={part.heading}
                sessionId={sessionId}
                name={name}
                part={part}
                title={words ? t(words, { name }) : seen(part.heading)}
                kept={kept}
                onEmptied={() => keepFocus(top.current, back?.current)}
              />
            );
          })}
        </ul>
      </div>
    </Line>
  );
}
