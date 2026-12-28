// The Heinzel's picture as the way to what can be changed about it. In the chat's head it is a button for everybody;
// beside the answers and in an empty chat the same press is there for a pointer and a finger alone, for the keyboard and
// a screen reader have it once, in the head.
import { PencilLine } from "lucide-react";
import type { ReactNode, RefObject } from "react";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

export function FacePress({
  name,
  button,
  className,
  pencil,
  onPress,
  children,
}: Readonly<{
  name: string;
  /** The one in the head, which the keyboard reaches. */
  button?: RefObject<HTMLButtonElement | null>;
  className?: string;
  /** How large the sign that says it can be changed is, and where. */
  pencil?: string;
  onPress: () => void;
  children: ReactNode;
}>) {
  const words = t("customize.open", { name });
  return (
    <button
      ref={button}
      type="button"
      data-face-press=""
      title={words}
      {...(button ? { "data-pane-action": "", "aria-label": words } : { "aria-hidden": true, tabIndex: -1 })}
      // Without a place for the keyboard it takes no focus either.
      onMouseDown={button ? undefined : (event) => event.preventDefault()}
      onClick={onPress}
      className={cn("group/face relative shrink-0 cursor-pointer rounded-full outline-none", className)}
    >
      {children}
      <span
        aria-hidden
        className={cn(
          "absolute flex items-center justify-center rounded-full border border-border bg-card text-foreground opacity-0 group-hover/face:opacity-100 group-focus-visible/face:opacity-100 pointer-coarse:opacity-100",
          pencil ?? "-right-1 -bottom-1 size-4 [&_svg]:size-2.5",
        )}
      >
        <PencilLine />
      </span>
    </button>
  );
}

/** The ring round a picture that can be pressed, inside of the larger place a finger has for it. */
export const FACE_RING =
  "rounded-full ring-ring group-hover/face:ring-2 group-focus-visible/face:ring-2 group-focus-visible/face:ring-offset-1";
/** A small picture beside an answer: 44 px for a finger, into the margin and the space before the words. */
export const FACE_BESIDE = "self-start before:absolute before:-inset-y-2.5 before:-right-2 before:-left-3";
