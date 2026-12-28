// The small lying bar in the message field: how full the Heinzel's room is, live while an answer grows. Calm as long as
// hz mends it by itself; a colour only where the person can do something. It says what it is to whoever rests on it, with
// a pointer or with the keyboard, and a press opens what goes along.
import type { RefObject } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { needsYou, type RoomSays, roomWords, type TalkRoom, talkPercent } from "./room";

type Props = {
  name: string;
  room: TalkRoom & RoomSays;
  open: boolean;
  button: RefObject<HTMLButtonElement | null>;
  onPress: () => void;
};

export function RoomSign({ name, room, open, button, onPress }: Readonly<Props>) {
  const says = roomWords(name, room);
  const yours = needsYou(room);
  return (
    <Button
      ref={button}
      type="button"
      variant="ghost"
      size="icon"
      data-pane-action
      aria-label={says}
      title={says}
      aria-expanded={open}
      onClick={onPress}
      className={cn("group relative h-10.5 w-11 shrink-0 rounded-full", open && "bg-accent")}
    >
      <span aria-hidden className="flex h-2 w-6 overflow-hidden rounded-full border border-icon p-px">
        <span
          className={cn(
            "rounded-full motion-safe:transition-[width] motion-safe:duration-500",
            yours ? "bg-warn" : "bg-icon",
          )}
          // A little is always to be seen: an empty bar would say that it knows nothing.
          style={{ width: `${yours ? 100 : Math.max(10, talkPercent(room))}%` }}
        />
      </span>
      {!open && (
        <span
          aria-hidden
          data-room-says=""
          className="pointer-events-none absolute right-0 bottom-full mb-2 hidden w-max max-w-60 rounded-lg border border-border bg-popover px-2.5 py-1.5 text-left text-xs font-normal whitespace-normal text-popover-foreground shadow-md group-focus-visible:block"
        >
          {says}
        </span>
      )}
    </Button>
  );
}
