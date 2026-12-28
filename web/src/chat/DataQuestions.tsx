// A Heinzel's question whether it may read a kind of your data, as a card in its chat (ADR 0193). Every word is hz's own:
// the server names only the question, the kind and the AI. Nothing is preselected, and only a press here answers it.
import { useId, useRef } from "react";
import type { SchemaDataClosed, SchemaDataQuestion } from "@/api/client";
import { type DataAnswer, useAnswerDataQuestion, useDataRights } from "@/api/queries";
import { useThere } from "@/api/there";
import { onFirstClick } from "@/chat/firstClick";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { CARD, CardHead } from "@/heinzel/jobs/QuestionCard";
import { t } from "@/i18n";
import { useFollows } from "@/lib/useFollows";
import { cn } from "@/lib/utils";

const ANSWERS = ["hour", "always", "no"] as const satisfies readonly DataAnswer[];
/** What holds for longer is said where the Heinzel lives (ADR 0243). */
const ANSWERS_THERE = ["once", "no"] as const satisfies readonly DataAnswer[];

function Question({
  question,
  name,
  look,
  ai,
  busy,
  place,
  onAnswer,
}: {
  question: SchemaDataQuestion;
  name: string;
  look: HeinzelLook;
  ai: string;
  busy: boolean;
  /** The other computer it lives on; without it, it lives here. */
  place: string | undefined;
  onAnswer: (answer: DataAnswer) => void;
}) {
  const title = useId();
  const sees = useId();
  return (
    <li ref={useFollows()}>
      <section data-asks-you="" aria-labelledby={title} aria-describedby={sees} className={cn(CARD, "border-warn")}>
        <CardHead id={title} look={look}>
          {t("data.wants", { name, kind: t(`data.kind.${question.kind}`) })}
        </CardHead>
        <p id={sees}>{t(`data.sees.${question.kind}`, { ai })}</p>
        {place === undefined ? (
          <>
            <p className="text-xs text-muted-foreground">{t("data.hourMeans")}</p>
            <p className="text-xs text-muted-foreground">{t("data.alwaysMeans", { name })}</p>
          </>
        ) : (
          <p className="text-xs text-muted-foreground">{t("there.onceMeans", { place })}</p>
        )}
        <div className="flex flex-wrap gap-2">
          {(place === undefined ? ANSWERS : ANSWERS_THERE).map((answer) => (
            <Button
              key={answer}
              type="button"
              data-pane-action
              disabled={busy}
              onClick={onFirstClick(() => onAnswer(answer))}
            >
              {t(`data.${answer}`)}
            </Button>
          ))}
        </div>
      </section>
    </li>
  );
}

/**
 * The open questions of `name`, but none while it answers (`busy`); `onGoOn` has the message answered that hz wrote for
 * the press. It stays mounted then, so that a keyboard finds itself where the pressed card was.
 */
export function DataQuestions({
  sessionId,
  name = t("chat.yourHeinzel"),
  look = {},
  newest,
  busy,
  onGoOn,
}: {
  sessionId: string;
  name?: string;
  look?: HeinzelLook;
  newest: string;
  busy: boolean;
  onGoOn: (request: { request_id: string; message: string }) => void;
}) {
  const place = useThere(sessionId)?.workspace;
  const rights = useDataRights(sessionId, newest);
  const answer = useAnswerDataQuestion(sessionId);
  const box = useRef<HTMLElement>(null);
  if (rights.isError) return <p role="alert">{t("data.unavailable")}</p>;
  const open = busy ? [] : (rights.data?.questions ?? []);
  if (open.length === 0 && !answer.isSuccess && !answer.isError) return null;
  return (
    <section
      ref={box}
      tabIndex={-1}
      aria-label={t("data.questionsTitle", { name })}
      className="space-y-2 text-sm outline-none"
    >
      {answer.isError && <p role="alert">{t("data.answerFailed")}</p>}
      {answer.isSuccess && (
        <p role="status" className="sr-only">
          {t("data.answered")}
        </p>
      )}
      <ol className="space-y-2">
        {open.map((question) => (
          <Question
            key={question.id}
            question={question}
            name={name}
            look={look}
            ai={rights.data?.ai ? t("data.itsAi", { ai: rights.data.ai }) : t("data.someAi")}
            busy={answer.isPending || rights.isFetching}
            place={place}
            onAnswer={(given) => {
              if (answer.isPending) return;
              answer.mutate(
                { question: question.id, answer: given },
                {
                  onSuccess: ({ request_id, message }) => {
                    box.current?.focus(); // the pressed card goes away: the keyboard stays where it was
                    if (request_id && message) onGoOn({ request_id, message });
                  },
                },
              );
            }}
          />
        ))}
      </ol>
    </section>
  );
}

/**
 * What an answer asked and the person left by writing something else (ADR 0193, point 4): it stays where it was asked,
 * says so, and takes no press. The chat hands the questions in, so that a row it keeps is drawn again when one closes.
 */
export function TurnClosedQuestions({ closed, name }: { closed: SchemaDataClosed[]; name: string }) {
  return closed.map(({ id, kind }) => (
    <p key={id} className={cn(CARD, "text-muted-foreground")}>
      {t("data.closed", { name, kind: t(`data.kind.${kind}`) })}
    </p>
  ));
}
