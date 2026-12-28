// The window of the button beside Send: which model answers here and how hard it thinks. On a phone a sheet from below.
import { useEffect, useId, useRef } from "react";
import type { SchemaSessionMessage } from "@/api/schema";
import { Frame, SHEET } from "@/chat/inside/Frame";
import { whoPays } from "@/chat/inside/money";
import { CONVERSATION } from "@/chat/showInChat";
import { t } from "@/i18n";
import { useWidth } from "@/lib/useWidth";
import { ModelChoice } from "./ModelChoice";
import type { ChatModel } from "./useChatModel";

const WINDOW = { current: null };
/** Less than this from the end is at the end. */
const NEAR = 120;
type Props = { of: ChatModel; name: string; messages: readonly SchemaSessionMessage[] };

export function ModelWindow(props: Readonly<Props>) {
  return props.of.open && props.of.offers ? <Open {...props} /> : null;
}

function Open({ of, name, messages }: Readonly<Props>) {
  const heading = useId();
  const form = useWidth(WINDOW) < SHEET ? "sheet" : "above";
  const title = t("model.title", { name });
  return (
    <Frame form={form} label={title} opener={of.button} onClose={of.close} fits>
      <div className="flex min-h-0 flex-col gap-3 overflow-y-auto overscroll-contain px-4 pt-3 pb-4">
        <h2 id={heading} className="text-ui font-medium">
          {title}
        </h2>
        <ModelChoice of={of} labelledBy={heading} pays={whoPays(messages)} />
      </div>
    </Frame>
  );
}

/** At the end of the talk, once something else was chosen: "From here on: Haiku 5.5, low". */
export function FromHereOn({ of }: Readonly<{ of: ChatModel }>) {
  const { fromHere } = of;
  const line = useRef<HTMLParagraphElement>(null);
  const runs = fromHere && [fromHere.title, fromHere.effort_title?.toLowerCase()].filter(Boolean).join(", ");
  // Who stands at the end of the talk sees the line come; who reads further up stays there.
  useEffect(() => {
    const talk = runs ? line.current?.closest<HTMLElement>(`[${CONVERSATION}]`) : null;
    if (talk && talk.scrollHeight - talk.scrollTop - talk.clientHeight < NEAR) talk.scrollTop = talk.scrollHeight;
  }, [runs]);
  return (
    <p ref={line} role="status" data-from-here="" className="text-center text-xs text-muted-foreground empty:hidden">
      {runs && t("model.fromHere", { runs })}
    </p>
  );
}
