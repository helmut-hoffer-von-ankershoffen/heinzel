// Under an answer, in one quiet line: how it came about, folded, and what can be done with it. Under the person's newest
// words: change them and send again. All of it is always there, for a finger can't hover.
import { Check, Copy, PencilLine, RotateCcw } from "lucide-react";
import type { ReactNode } from "react";
import type { SchemaSessionMessage } from "@/api/schema";
import { CostLine } from "@/chat/CostLine";
import { clock, Fold, StepsTaken } from "@/chat/WorkingLine";
import { PaneAction } from "@/components/PaneActions";
import { t } from "@/i18n";
import { useCopy } from "./copy";
import { plainText } from "./plainText";

/** How the answer came about, always under one name: its steps, how long it took, and the record of its tools. */
function About({
  sessionId,
  message,
  children,
}: {
  sessionId: string;
  message: SchemaSessionMessage;
  children?: ReactNode;
}) {
  const { turn_id: turn, steps, seconds } = message;
  if (turn && steps)
    return (
      <StepsTaken sessionId={sessionId} turnId={turn} steps={steps} seconds={seconds}>
        {children}
      </StepsTaken>
    );
  const said = [
    steps === 0 && t("chat.steps.none"),
    typeof seconds === "number" && t("chat.steps.took", { time: clock(seconds) }),
  ].filter(Boolean);
  if (said.length === 0 && !children) return null;
  return (
    <div data-steps-taken="">
      <Fold summary={<span>{t("answer.more")}</span>}>
        {said.length > 0 && <p>{said.join(" ")}</p>}
        {children}
      </Fold>
    </div>
  );
}

export function AnswerFoot({
  sessionId,
  message,
  record,
  onAgain,
}: {
  sessionId: string;
  message: SchemaSessionMessage;
  /** What hz recorded about the answer's tools. */
  record?: ReactNode;
  /** Asks the same once more; only under the newest answer, and only while a message can be sent. */
  onAgain?: () => void;
}) {
  const [copied, copy] = useCopy();
  return (
    <div data-answer-foot="" className="flex min-w-0 items-start gap-1 text-xs text-muted-foreground">
      {/* The first sign stands below the first letter, not its target's edge. */}
      <div className="-ml-2 flex shrink-0 items-center pointer-coarse:-ml-3.5">
        <PaneAction ghost icon={copied === "yes" ? Check : Copy} onClick={() => copy(plainText(message.text))}>
          {t(copied === "yes" ? "answer.copied" : "answer.copy")}
        </PaneAction>
        {onAgain && (
          <PaneAction ghost icon={RotateCcw} onClick={onAgain}>
            {t("answer.again")}
          </PaneAction>
        )}
      </div>
      <div className="min-w-0 flex-1 pointer-coarse:[&_summary]:min-h-11">
        <About sessionId={sessionId} message={message}>
          {record || null}
        </About>
        <div className="flex min-h-9 items-center empty:hidden pointer-coarse:min-h-11">
          <CostLine message={message} />
        </div>
      </div>
      <span role="status" className="sr-only">
        {copied === "no" ? "" : t(copied === "yes" ? "answer.copied" : "answer.notCopied")}
      </span>
    </div>
  );
}

/** Beside the person's newest words, once they were answered. */
export const OwnFoot = ({ onChange, disabled }: { onChange: () => void; disabled: boolean }) => (
  <div data-own-foot="" className="shrink-0 text-muted-foreground pointer-coarse:-mb-1">
    <PaneAction ghost icon={PencilLine} disabled={disabled} onClick={onChange}>
      {t("answer.change")}
    </PaneAction>
  </div>
);
