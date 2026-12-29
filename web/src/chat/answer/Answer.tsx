// An answer of a Heinzel in the chat: Markdown with its widgets, and lists that can be ticked off.
import { Children, isValidElement, type ReactNode, useContext, useMemo } from "react";
import type { Components } from "react-markdown";
import { useThere } from "@/api/there";
import { prefillDurableDraft } from "@/chat/durableDraft";
import { Mend } from "@/components/diagram/Diagram";
import { answerComponents, PlainImage, Prose, type ProseState, WrittenHere } from "@/components/Prose";
import { cn } from "@/lib/utils";
import { Picture } from "./Picture";
import { AnswerPlace } from "./place";
import { referenceOf } from "./reference";
import { useTick } from "./ticks";
import { FENCES } from "./Widgets";

type Held = { type?: string; checked?: boolean; children?: ReactNode };
const isBox = (child: ReactNode) => isValidElement<Held>(child) && child.props.type === "checkbox";
const isList = (child: ReactNode) => isValidElement(child) && (child.type === "ul" || child.type === "ol");

/** One entry to tick off: the whole line is the target, and what lies below it stays an entry of its own. */
function Tick({
  message,
  at,
  written,
  children,
}: {
  message: string;
  at: number;
  written: boolean;
  children: ReactNode;
}) {
  const [ticked, press] = useTick(message, at, written);
  return (
    <label className="flex cursor-pointer items-start gap-2.5 py-1 pointer-coarse:min-h-11 pointer-coarse:py-2.5">
      <input
        type="checkbox"
        checked={ticked}
        // An answer that is still being written has no name yet, and nothing in it can be pressed.
        disabled={!message}
        onChange={press}
        className="mt-0.75 size-4 shrink-0 accent-primary"
      />
      <span className={cn("min-w-0 [&>p]:my-0", ticked && "text-muted-foreground line-through")}>{children}</span>
    </label>
  );
}

const Item: Components["li"] = ({ node, children, className }) => {
  const place = useContext(AnswerPlace);
  if (!place || !className?.includes("task-list-item")) return <li className={className}>{children}</li>;
  // A loose list wraps the line, and its box, into a paragraph.
  const parts = Children.toArray(children).flatMap((child) =>
    isValidElement<Held>(child) && Children.toArray(child.props.children).some(isBox)
      ? Children.toArray(child.props.children)
      : [child],
  );
  const box = parts.find(isBox);
  const written = isValidElement<Held>(box) && Boolean(box.props.checked);
  const below = parts.filter(isList);
  const line = parts.filter((part) => !isBox(part) && !isList(part));
  return (
    <li className={className}>
      <Tick message={place.messageId} at={node?.position?.start.offset ?? 0} written={written}>
        {line}
      </Tick>
      {below}
    </li>
  );
};

/** Only a picture hz keeps is drawn; any other address in an answer is a link, for the browser asks no strange site. */
const imageIn =
  (state: ProseState): Components["img"] =>
  ({ src, alt = "", title }) => {
    const reference = referenceOf(src);
    if (reference) return <Picture reference={reference} alt={alt} source={title} writing={state === "writing"} />;
    return state === "writing" ? <span>{alt}</span> : <PlainImage src={src} alt={alt} />;
  };

const DRAWN = answerComponents(FENCES, Item, imageIn);

export function Answer({
  sessionId,
  messageId,
  text,
  state = "whole",
}: {
  sessionId: string;
  messageId: string;
  text: string;
  state?: ProseState;
}) {
  const here = useThere(sessionId) === undefined;
  const place = useMemo(() => ({ sessionId, messageId }), [sessionId, messageId]);
  const mend = useMemo(() => (words: string) => prefillDurableDraft(sessionId, words), [sessionId]);
  return (
    <AnswerPlace.Provider value={place}>
      <WrittenHere.Provider value={here}>
        <Mend.Provider value={state === "whole" ? mend : null}>
          <Prose state={state} drawn={DRAWN} className="[&>:first-child]:mt-0 [&>:last-child]:mb-0">
            {text}
          </Prose>
        </Mend.Provider>
      </WrittenHere.Provider>
    </AnswerPlace.Provider>
  );
}
