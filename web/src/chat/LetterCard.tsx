// A text a Heinzel wrote that would go to somebody, whole, as it goes out (ADR 0197): for whom, about what, when it
// leaves. Approve is a yes to exactly this text. Amend tells the Heinzel in a word what should be different: it writes
// a new text, on a card of its own that needs its own yes, and this card is gone.

import { useQueryClient } from "@tanstack/react-query";
import { Check, PencilLine, X } from "lucide-react";
import { type FormEvent, type RefObject, useEffect, useId, useRef, useState } from "react";
import type { SchemaChatAction } from "@/api/client";
import { keys } from "@/api/keys";
import { Details, ReviewDecision, type ReviewRead, Values } from "@/chat/ActionCard";
import { FirstAnswer } from "@/chat/FirstAnswer";
import { onFirstClick } from "@/chat/firstClick";
import type { HeinzelLook } from "@/components/heinzel";
import { StableTextarea } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { heinzelChanged } from "@/heinzel/changed";
import { CARD, CardHead } from "@/heinzel/jobs/QuestionCard";
import { t } from "@/i18n";
import { sendQuickEntry } from "@/layout/quickEntryModel";
import { cn } from "@/lib/utils";

export type Letter = NonNullable<SchemaChatAction["letter"]>;

const LONGEST = 2000;

type Amending = { kind: "no" } | { kind: "asked" | "writing"; word: string } | { kind: "failed"; why: string };

export function LetterCard({
  action,
  letter,
  chat,
  sessionId,
  name,
  look = {},
  busy,
  onDecide,
  reads,
  amended,
}: {
  action: SchemaChatAction;
  letter: Letter;
  /** The id of the chat the card stands in. */
  chat: string;
  sessionId: string;
  name: string;
  look?: HeinzelLook;
  busy: boolean;
  onDecide: (approve: boolean) => void;
  reads: readonly ReviewRead[];
  /** The id of the text that is being written anew. */
  amended: RefObject<string>;
}) {
  const client = useQueryClient();
  const [amending, setAmending] = useState<Amending>({ kind: "no" });
  const title = useId();
  const problem = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const whom = letter.whom.join(", ");
  const writing = amending.kind === "writing";
  const open = amending.kind === "asked";
  const [card] = reads;
  const before = action.before;
  useEffect(() => {
    if (open) field.current?.focus();
  }, [open]);
  useEffect(() => {
    if (!action.instead || amended.current !== action.instead) return;
    amended.current = "";
    heading.current?.focus();
  }, [action.instead, amended]);

  const amend = async (word: string) => {
    amended.current = action.id;
    setAmending({ kind: "writing", word });
    const outcome = await sendQuickEntry({
      sessionId,
      requestId: crypto.randomUUID(),
      text: word, // only what the person typed: the subject is a stranger's word, never theirs
      about: `${chat}/${action.id}`,
      onDelivered: () => void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) }),
    });
    void heinzelChanged(client); // what was said to the letter's Heinzel is a talk like any other
    if (outcome === "replied") await card?.refetch(); // with a new text this card is gone before the next line counts
    setAmending(
      outcome === "replied" || outcome === "working"
        ? { kind: "failed", why: t("letter.notWritten", { name }) }
        : { kind: "failed", why: t("letter.notSaid", { name }) },
    );
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (open && amending.word.trim()) void amend(amending.word.trim());
  };

  return (
    <li>
      <section
        data-card=""
        data-asks-you={open ? "" : undefined}
        aria-labelledby={title}
        className={cn(CARD, "border-warn")}
      >
        <CardHead id={title} look={look} heading={heading}>
          {t("chat.wants", { name, does: action.does })}
        </CardHead>
        {action.instead && <p>{t("letter.anew")}</p>}
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          <dt className="text-muted-foreground">{t("letter.for")}</dt>
          <dd className="[overflow-wrap:anywhere]">{whom}</dd>
          {letter.mailbox && (
            <>
              <dt className="text-muted-foreground">{t("letter.from")}</dt>
              <dd className="[overflow-wrap:anywhere]">{letter.mailbox}</dd>
            </>
          )}
          {letter.subject && (
            <>
              <dt className="text-muted-foreground">{t("letter.about")}</dt>
              <dd className="[overflow-wrap:anywhere]">{letter.subject}</dd>
            </>
          )}
          <dt className="text-muted-foreground">{t("letter.leaves")}</dt>
          <dd>{letter.leaves}</dd>
        </dl>
        {action.note && <p className="font-medium text-warn [overflow-wrap:anywhere]">{action.note}</p>}
        <FirstAnswer before={before} />
        <p className="rounded-md border border-border bg-background p-3 whitespace-pre-wrap [overflow-wrap:anywhere]">
          {letter.text}
        </p>
        <Values values={letter.more ?? []} />
        {action.more && <p className="text-xs text-muted-foreground">{action.more}</p>}
        {writing && <p role="status">{t("letter.writing", { name })}</p>}
        {amending.kind === "failed" && (
          <p role="alert" id={problem} className="font-medium">
            {amending.why}
          </p>
        )}
        {open ? (
          <form onSubmit={submit} className="flex flex-col gap-2">
            <label className="flex flex-col gap-1">
              {t("letter.what")}
              <StableTextarea
                ref={field}
                value={amending.word}
                onValue={(word) => setAmending({ kind: "asked", word })}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) submit(event);
                }}
                maxLength={LONGEST}
                rows={2}
                grows
                placeholder={t("letter.hint")}
                className="w-full resize-none rounded-md border bg-background px-2 py-1.5 text-base sm:text-sm"
              />
            </label>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" variant="solid" data-pane-action disabled={!amending.word.trim()}>
                {t("letter.again")}
              </Button>
              <Button type="button" variant="outline" data-pane-action onClick={() => setAmending({ kind: "no" })}>
                {t("letter.leave")}
              </Button>
            </div>
          </form>
        ) : (
          <ReviewDecision reads={reads}>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="solid"
                data-pane-action
                disabled={busy || writing}
                aria-label={t(before ? "letter.secondLabel" : "letter.approveLabel", { whom })}
                onClick={onFirstClick(() => onDecide(true))}
              >
                <Check aria-hidden />
                {t(before ? "letter.second" : "letter.approve")}
              </Button>
              <Button
                type="button"
                variant="outline"
                data-pane-action
                disabled={busy || writing}
                aria-label={t("letter.amendLabel", { whom })}
                onClick={() => setAmending({ kind: "asked", word: "" })}
              >
                <PencilLine aria-hidden />
                {t("letter.amend")}
              </Button>
              <Button
                type="button"
                variant="outline"
                data-pane-action
                disabled={busy || writing}
                aria-label={t("letter.rejectLabel", { whom })}
                onClick={onFirstClick(() => onDecide(false))}
              >
                <X aria-hidden />
                {t("letter.reject")}
              </Button>
            </div>
          </ReviewDecision>
        )}
        <Details action={action} />
      </section>
    </li>
  );
}
