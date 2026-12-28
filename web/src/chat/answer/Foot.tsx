// Under an answer, in one quiet line: how it came about, folded, and what can be done with it. All of it is always
// there, for a finger can't hover.
import { Check, Copy, RotateCcw } from "lucide-react";
import type { ReactNode } from "react";
import type { SchemaSessionMessage } from "@/api/schema";
import { PaneAction } from "@/components/PaneActions";
import { t } from "@/i18n";
import { About } from "./About";
import { useCopy } from "./copy";
import { plainText } from "./plainText";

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
        <About sessionId={sessionId} message={message} record={record} />
      </div>
      <span role="status" className="sr-only">
        {copied === "no" ? "" : t(copied === "yes" ? "answer.copied" : "answer.notCopied")}
      </span>
    </div>
  );
}
