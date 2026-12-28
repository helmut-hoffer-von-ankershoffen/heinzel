// The small lying bar in the message field: how full the Heinzel's room is, live while an answer grows. Calm as long as
// hz mends it by itself; a colour only where the person can do something. It says what it is to whoever rests on it, with
// a pointer or with the keyboard, and a press leads inside the Heinzel, to all it has in mind.
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { needsYou, type RoomSays, roomWords, type TalkRoom, talkPercent } from "./room";

type Props = {
  name: string;
  room: TalkRoom & RoomSays;
  /** Gets the button, which has the focus back later. */
  onPress: (button: HTMLElement) => void;
};

export function RoomSign({ name, room, onPress }: Readonly<Props>) {
  const says = t("room.sign", { room: roomWords(name, room), name });
  const yours = needsYou(room);
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      data-pane-action
      aria-label={says}
      title={says}
      onClick={(event) => onPress(event.currentTarget)}
      className="group relative h-10.5 w-11 shrink-0 rounded-full"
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
      <span
        aria-hidden
        data-room-says=""
        className="pointer-events-none absolute right-0 bottom-full mb-2 hidden w-max max-w-60 rounded-lg border border-border bg-popover px-2.5 py-1.5 text-left text-xs font-normal whitespace-normal text-popover-foreground shadow-md group-focus-visible:block"
      >
        {says}
      </span>
    </Button>
  );
}
