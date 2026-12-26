// Where a section of the talk begins: its time, and its heading once it has one. Without a heading the time alone, for
// the words that would stand here are the message right below. The line lies in the room every message keeps above it
// for its own time (MessageTime), at the right edge of its bubble, so it can come later and moves nothing.
import { timeOfDay } from "@/lib/dayTime";
import type { ChatTime } from "./useChatTime";

export function SectionLine({ time, place, firstOfDay }: { time: ChatTime; place: number; firstOfDay: boolean }) {
  const begins = time.begins.get(place);
  // The very first one, and a day's first without a heading, have the day's own line above them.
  if (!time.walks || !begins || (firstOfDay && !begins.section.title)) return null;
  const { at, title } = begins.section;
  return (
    <h4
      data-section-line=""
      className="pointer-events-none absolute top-0 right-0 h-4 w-max max-w-60 truncate text-right text-xs leading-4 font-normal text-muted-foreground"
    >
      <time dateTime={at} className="tabular-nums">
        {timeOfDay(at, time.zone)}
      </time>
      {title && ` · ${title}`}
    </h4>
  );
}
