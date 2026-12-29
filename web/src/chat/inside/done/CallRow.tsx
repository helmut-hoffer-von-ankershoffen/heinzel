// One call of a tool: opened it shows what went in and what came back, for a command what it prints, and for a
// sub-Heinzel each call it made. It stands in "Look inside" and among the steps of an answer, there in the language of
// the talk (ADR 0252).
import { Ban, Check, CircleDashed, CircleStop, Equal, Hourglass, Loader2, type LucideIcon, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import type { SchemaDoneCall, SchemaDoneCallOpened } from "@/api/schema";
import { useOpened } from "@/chat/steps/opened";
import { Reading } from "@/chat/steps/Reading";
import { useShown } from "@/chat/steps/shown";
import { useInTalk, useSay } from "@/chat/steps/talk";
import { howWords, lasting } from "@/chat/steps/words";
import { Button } from "@/components/ui/button";
import { timeOfDay } from "@/lib/dayTime";
import { Row } from "../Block";
import { Kept, Quiet, Under } from "./Pieces";
import { Command } from "./Printed";
import { useCall } from "./read";
import { facts, when } from "./words";

const SIGNS: Record<SchemaDoneCall["status"], LucideIcon> = {
  completed: Check,
  failed: X,
  stopped: CircleStop,
  denied: Ban,
  unchanged: Equal,
  impossible: X,
  proposed: Hourglass,
  running: Loader2,
  dropped: CircleDashed,
};

/** The first line of what a sub-Heinzel's answer comes in; the heading says it. */
const FOUND = /^What your (?:helper|sub-Heinzel) found:\n/;

/** Who was asked, for what and how much was found, where hz may keep nothing else of a web search. */
function Searched({ of }: Readonly<{ of: NonNullable<SchemaDoneCallOpened["searched"]> }>) {
  const say = useSay();
  const found = of.found ?? 0;
  const key = of.why ? "steps.searched" : found === 1 ? "steps.searchedOne" : "steps.searchedFound";
  return <Quiet>{say(key, { words: of.words, who: of.goes_to, count: found })}</Quiet>;
}

function Words({
  opened,
  helper,
  found,
  waits,
  onAll,
}: Readonly<{
  opened: SchemaDoneCallOpened;
  /** What came back are the words of a sub-Heinzel. */
  helper: boolean;
  /** And it did what it was sent for. */
  found: boolean;
  waits: boolean;
  onAll?: () => void;
}>) {
  const say = useSay();
  const went = opened.went_in ?? [];
  const [only] = went;
  const kept = opened.copy_kept === "yes";
  return (
    <>
      {opened.searched && <Searched of={opened.searched} />}
      {(kept || went.length > 0) && (
        <Kept title={say("steps.wentIn")}>
          {went.length === 1 && only
            ? only.value
            : went.map(({ name, value }) => `${name}: ${value}`).join("\n") || say("steps.nothingIn")}
        </Kept>
      )}
      {opened.outside && kept && opened.came_back && <Quiet>{say("steps.outside")}</Quiet>}
      {waits ? (
        <Quiet>{say("steps.notBack")}</Quiet>
      ) : !kept ? (
        <Quiet>{say(`steps.noCopy.${opened.copy_kept as "run" | "search" | "no"}`)}</Quiet>
      ) : opened.came_back ? (
        <Kept title={say(found ? "steps.found" : "steps.cameBack")} mono={!helper}>
          {helper ? opened.came_back.replace(FOUND, "") : opened.came_back}
        </Kept>
      ) : (
        <Quiet>{opened.ended || say(opened.back_kept === false ? "steps.notKept" : "steps.nothingBack")}</Quiet>
      )}
      {kept && opened.whole === false && (
        <>
          <Quiet>{say(onAll ? "steps.cut" : "steps.cutForGood")}</Quiet>
          {onAll && (
            <Button type="button" data-pane-action size="sm" className="self-start" onClick={onAll}>
              {say("steps.all")}
            </Button>
          )}
        </>
      )}
      {opened.hidden && <Quiet>{say("steps.hidden")}</Quiet>}
    </>
  );
}

function Opened({
  sessionId,
  call,
  live,
  onRead,
}: Readonly<{ sessionId: string; call: SchemaDoneCall; live: boolean; onRead: () => void }>) {
  const say = useSay();
  const inTalk = useInTalk();
  const [all, setAll] = useState(false);
  const read = useCall(sessionId, call, all, live);
  const inner = call.calls ?? [];
  const commands = call.commands ?? [];
  // What a command prints says it all, unless one of them did not begin, or the call itself failed: then that counts too.
  const itself = call.status === "failed" ? !call.commands_failed : ["denied", "proposed"].includes(call.status);
  const told = commands.length > 0 && !call.not_begun && !itself;
  const waits = (read.data?.coming || (live && read.data?.copy_kept === "no")) ?? false;
  const helper = call.tool === "hz:helper";
  const [known, setKnown] = useState<readonly string[]>([]);
  const knows = useCallback((id: string) => setKnown((now) => (now.includes(id) ? now : [...now, id])), []);
  const there = Boolean(read.data) && commands.every((id) => known.includes(id));
  useEffect(() => {
    if (there) onRead();
  }, [there, onRead]);
  return (
    <Under>
      {commands.map((command) => (
        <Command
          key={command}
          sessionId={sessionId}
          id={command}
          onRead={knows}
          went={commands.length > 1 ? call.went?.find(({ id }) => id === command) : undefined}
        />
      ))}
      {told ? null : read.data ? (
        <Words
          opened={read.data}
          helper={helper}
          found={helper && call.status === "completed"}
          waits={waits}
          onAll={all ? undefined : () => setAll(true)}
        />
      ) : (
        <Reading read={read} />
      )}
      {inTalk && call.status === "proposed" && <Quiet>{say("steps.card")}</Quiet>}
      {inner.length > 0 && (
        <div className="flex min-w-0 flex-col gap-1">
          <p className="text-xs font-medium text-muted-foreground">{say("steps.itsSteps")}</p>
          <CallList sessionId={sessionId} calls={inner} live={live} />
        </div>
      )}
    </Under>
  );
}

export function CallRow({
  sessionId,
  call,
  live = false,
}: Readonly<{
  sessionId: string;
  call: SchemaDoneCall;
  /** Its answer is still being worked on. */
  live?: boolean;
}>) {
  const say = useSay();
  const inTalk = useInTalk();
  const [open, setOpen] = useOpened(`${sessionId}.${call.id}`);
  const { place, pressed, read } = useShown<HTMLLIElement>(open);
  return (
    <li ref={place} className="flex flex-col">
      <Row
        icon={SIGNS[call.status]}
        title={call.about ? `${call.title}: ${call.about}` : call.title}
        note={facts(
          howWords(say, call),
          inTalk ? timeOfDay(call.at) : when(call.at),
          call.seconds != null && lasting(say, call.seconds),
        )}
        expanded={open}
        onClick={() => {
          pressed();
          setOpen(!open);
        }}
      />
      {open && <Opened sessionId={sessionId} call={call} live={live} onRead={read} />}
    </li>
  );
}

export function CallList({
  sessionId,
  calls,
  live,
}: Readonly<{ sessionId: string; calls: SchemaDoneCall[]; live?: boolean }>) {
  return (
    <ul className="flex flex-col">
      {calls.map((call) => (
        <CallRow key={call.id} sessionId={sessionId} call={call} live={live} />
      ))}
    </ul>
  );
}
