// A Heinzel's question whether it may read a kind of your data, as a card in its chat (ADR 0193). Every word is hz's own:
// the server names only the question, the kind and the AI. Nothing is preselected, and only a press here answers it.
import { useId, useRef } from "react";
import type { SchemaDataQuestion } from "@/api/client";
import { type DataAnswer, useAnswerDataQuestion, useDataRights } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { useFollows } from "@/lib/useFollows";

const ANSWERS: readonly DataAnswer[] = ["always", "once", "no"];

function Question({
  question,
  name,
  ai,
  busy,
  onAnswer,
}: {
  question: SchemaDataQuestion;
  name: string;
  ai: string;
  busy: boolean;
  onAnswer: (answer: DataAnswer) => void;
}) {
  const title = useId();
  const sees = useId();
  return (
    <li ref={useFollows()} className="rounded-lg border border-warn bg-muted p-3 text-sm">
      <section aria-labelledby={title} aria-describedby={sees}>
        <h3 id={title} className="font-semibold [overflow-wrap:anywhere]">
          {t("data.wants", { name, kind: t(`data.kind.${question.kind}`) })}
        </h3>
        <p id={sees} className="mt-1">
          {t(`data.sees.${question.kind}`, { ai })}
        </p>
        <p className="mt-1 text-xs text-muted-foreground">{t("data.alwaysMeans", { name })}</p>
        <div className="mt-2 flex flex-wrap gap-2">
          {ANSWERS.map((answer) => (
            <Button
              key={answer}
              type="button"
              size="sm"
              data-pane-action
              disabled={busy}
              onClick={() => onAnswer(answer)}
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
  newest,
  busy,
  onGoOn,
}: {
  sessionId: string;
  name?: string;
  newest: string;
  busy: boolean;
  onGoOn: (request: { request_id: string; message: string }) => void;
}) {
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
            ai={rights.data?.ai ? t("data.itsAi", { ai: rights.data.ai }) : t("data.someAi")}
            busy={answer.isPending || rights.isFetching}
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
