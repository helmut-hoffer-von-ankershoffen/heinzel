// The first screen of a chat in which nothing was said yet: the Heinzel, one question, and three things to press that work
// on this hz. What needs a calendar, a mailbox or a tracker is offered only where one is there; no request is made for
// it, for the chat has read what its Heinzel may use anyway.
import { Bell, CalendarDays, ListChecks, type LucideIcon, Mail, PenLine, ShoppingBasket } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { queueDurableSend } from "@/chat/durableDraft";
import { FacePress } from "@/chat/inside/FacePress";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import { type MessageKey, t } from "@/i18n";

type Example = { icon: LucideIcon; says: MessageKey };
const MOST = 3;
/** From this hour on, people ask about tomorrow. */
const EVENING = 18;

/** What its person could ask, first what is about their own things. `has`: the kinds that can be read on this hz. */
export function examplesFor(has: readonly string[], hour: number): Example[] {
  const own: Example[] = [
    ...(has.includes("calendar")
      ? [{ icon: CalendarDays, says: hour < EVENING ? "empty.today" : "empty.tomorrow" } as const]
      : []),
    ...(has.includes("mail") ? [{ icon: Mail, says: "empty.mail" } as const] : []),
    ...(has.includes("work-items") ? [{ icon: ListChecks, says: "empty.work" } as const] : []),
  ];
  // One that shows what it does by itself is always among them.
  return [
    ...own.slice(0, MOST - 1),
    { icon: Bell, says: "empty.bins" } as const,
    { icon: ShoppingBasket, says: "empty.dinners" } as const,
    { icon: PenLine, says: "empty.greeting" } as const,
  ].slice(0, MOST);
}

/** hz may take long to say what it can read: then the examples that need nothing are shown, and they stay. */
const PATIENCE_MS = 600;

/** The examples, chosen once: nothing is exchanged under a finger that is on its way. */
function useExamples(sessionId: string): { examples: Example[]; role: string } {
  const jobs = useHeinzelJobs(sessionId);
  const [late, setLate] = useState(false);
  const chosen = useRef<{ of: string; examples: Example[] } | null>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: another Heinzel's chat waits anew
  useEffect(() => {
    setLate(false);
    const timer = window.setTimeout(() => setLate(true), PATIENCE_MS);
    return () => window.clearTimeout(timer);
  }, [sessionId]);
  if (chosen.current?.of !== sessionId) chosen.current = null;
  if (!chosen.current && (jobs.data || jobs.isError || late)) {
    const has = (jobs.data?.sources ?? [])
      .filter((source) => !source.problem && jobs.data?.readable.includes(source.data))
      .map((source) => source.data);
    chosen.current = { of: sessionId, examples: examplesFor(has, new Date().getHours()) };
  }
  return { examples: chosen.current?.examples ?? [], role: jobs.data?.role ?? "" };
}

export function EmptyChat({
  sessionId,
  name,
  look,
  waits = false,
  onFace,
}: {
  sessionId: string;
  name: string;
  look: HeinzelLook;
  /** It can't answer now, which is said above the field: then there is nothing to press here. */
  waits?: boolean;
  /** Its picture leads to what can be changed about it. */
  onFace?: () => void;
}) {
  const { examples, role } = useExamples(sessionId);
  return (
    <section
      aria-label={name}
      data-empty-chat=""
      className="mx-auto flex min-h-[55dvh] w-full max-w-sm flex-col items-center justify-center gap-5 py-4 text-center"
    >
      <FacePress
        name={name}
        onPress={onFace}
        className="rounded-2xl [--face-h:10rem] [--face-w:7rem]"
        pencil="right-0 bottom-0 size-7 [--face-h:1rem] [--face-w:1rem]"
      >
        <HeinzelAvatar {...look} alive className="h-40 w-28 rounded-2xl ring-ring group-hover/face:ring-2" />
      </FacePress>
      <div className="space-y-1">
        <h3 className="text-xl font-semibold">{waits ? name : t("empty.what")}</h3>
        {role && <p className="text-sm text-muted-foreground [overflow-wrap:anywhere]">{role}</p>}
      </div>
      {!waits && (
        // Its place is there before hz has said what can be read, so that nothing moves under a finger.
        <ul aria-label={t("empty.examples")} className="flex min-h-42 w-full flex-col gap-2">
          {examples.map(({ icon: Icon, says }) => (
            <li key={says}>
              <Button
                type="button"
                variant="outline"
                className="h-auto min-h-12 w-full justify-start gap-3 rounded-xl px-4 py-2 text-left font-normal"
                onClick={() => queueDurableSend(sessionId, t(says), "typed")}
              >
                <Icon aria-hidden className="text-muted-foreground" />
                {t(says)}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
