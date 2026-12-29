// The card of a new Heinzel in the chat: how it looks, its name, what it is there for, when it works, where it tells
// you, what it may use, what it costs and how to end it. One press makes it; nothing on the card can be changed, and its
// prompts stand there word for word, never folded.
import {
  Bell,
  BellOff,
  Brain,
  CirclePause,
  Clock,
  Gauge,
  ShieldCheck,
  Sun,
  TriangleAlert,
  Volume2,
} from "lucide-react";
import { type ReactNode, useId } from "react";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { appearanceLook } from "@/heinzel/look";
import { AskedRule } from "@/heinzel/rule/ShowRule";
import { t } from "@/i18n";
import { WhoseClock } from "@/place/WhoseClock";
import { BetweenFact } from "./BetweenFact";
import { ConnectButton, Fact, MayFacts, ReadsFact } from "./Facts";
import { FolderFacts } from "./Folder";
import { chosenWords } from "./JobAsk";
import { AfterReading, Guessed, WantedBy } from "./QuestionCard";
import { SetupLines } from "./SetupLines";
import { useNoticePlace, useUsage } from "./thisHz";
import type { HeinzelAsk, NewHeinzel, Source } from "./types";
import { timeWords } from "./when";
import { seen } from "./words";

export const FRAME = "flex min-w-0 flex-col gap-3 rounded-lg border bg-card p-4 text-sm";

/** The picture, as large before the press as after it, beside what is said about it. */
export function Portrait({ look, children }: { look: HeinzelLook | null; children: ReactNode }) {
  return (
    <div className="flex items-center gap-4">
      {look && <HeinzelAvatar view="full" {...look} className="h-20 w-auto shrink-0" />}
      <div className="flex min-w-0 flex-1 flex-col gap-1">{children}</div>
    </div>
  );
}

export function NewHeinzelCard({
  heinzel,
  home,
  sources = [],
  busy,
  problem,
  unable,
  afterReading = false,
  wantedBy = null,
  servers,
  heard,
  guessed,
  place: elsewhere,
  onAnswer,
}: {
  heinzel: NewHeinzel;
  home?: string;
  sources?: readonly Source[];
  busy: boolean;
  /** Why the last press did not count, in hz's words. */
  problem?: string | null;
  /** Why it could not work now, such as the chosen AI; it can be made all the same, and waits. */
  unable?: string | null;
  /** The Heinzel that suggests it had read private data before. */
  afterReading?: boolean;
  wantedBy?: string | null;
  /** Where git may sign in after a yes to its folder. */
  servers?: HeinzelAsk["servers"];
  /** Where the words came from that it had read. */
  heard?: HeinzelAsk["heard"];
  /** What of its times and its notifications nobody said. */
  guessed?: HeinzelAsk["guessed"];
  /** The other computer where its yes is pressed; here there is only the no. */
  place?: string;
  onAnswer: (yes: boolean) => void;
}) {
  const title = useId();
  const place = useNoticePlace();
  const uses = useUsage();
  const { name, role, jobs, access } = heinzel;
  const today = jobs.some((job) => job.today);
  // Who shows its report on Today needs no line about the notifications it does not send.
  const tells = [...new Set(jobs.map(({ tell }) => tell))].filter((tell) => !(today && tell === "never"));
  // Said only when the person spoke of it; else hz chooses by what the job needs.
  const thinking = [...new Set(jobs.map((job) => job.thinking))].filter((one) => !!one);
  const judged = [
    ...new Set(
      jobs.flatMap(({ runs_on: on }) => {
        const model = chosenWords(on);
        if (!on || !model) return [];
        return [on.why ? t("jobs.new.runsOn.why", { model, why: seen(on.why) }) : t("jobs.new.runsOn", { model })];
      }),
    ),
  ];
  return (
    <section data-asks-you="" aria-labelledby={title} className={`${FRAME} border-warn`}>
      <Portrait look={appearanceLook(heinzel.appearance)}>
        <p className="text-xs text-muted-foreground">{t("jobs.new.kind")}</p>
        <h3 id={title} className="text-lg font-semibold [overflow-wrap:anywhere]">
          {name}
        </h3>
        <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{role}</p>
      </Portrait>
      {wantedBy && <WantedBy agent={wantedBy} />}
      {afterReading && <AfterReading heard={heard} />}
      <Guessed guessed={guessed} />
      {/* Never folded: the yes covers these words, and a notification carries the title. */}
      {jobs.map((job) => (
        <div key={job.job_id} className="flex flex-col gap-1 border-l-2 border-border pl-3">
          <p className="font-medium [overflow-wrap:anywhere]">{seen(job.title)}</p>
          <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{job.task.split("\n").map(seen).join("\n")}</p>
          <AskedRule rule={job.when.rule} />
          <SetupLines setup={job.setup} />
        </div>
      ))}
      <ul className="flex flex-col gap-1">
        {jobs.map((job) => (
          <Fact key={job.job_id} icon={Clock}>
            {timeWords(job, jobs.length === 1)}
          </Fact>
        ))}
        {today && <Fact icon={Sun}>{t("jobs.new.today")}</Fact>}
        {tells.map((tell) => (
          <Fact key={tell} icon={tell === "never" ? BellOff : Bell}>
            {t(`jobs.new.tell.${tell}`, { place: place ?? "" })}
          </Fact>
        ))}
        {jobs.some((job) => job.with_sound && job.tell !== "never") && (
          <Fact icon={Volume2}>{t("jobs.other.with_sound.yes")}</Fact>
        )}
        {judged.map((one) => (
          <Fact key={one} icon={Brain}>
            {one}
          </Fact>
        ))}
        {thinking.map((one) => (
          <Fact key={one} icon={Brain}>
            {t(`jobs.new.thinking.${one}`)}
          </Fact>
        ))}
        {access.may.length === 0 && <Fact icon={ShieldCheck}>{t("jobs.new.noAccess")}</Fact>}
        <MayFacts may={access.may} home={home} sources={sources} />
        <ReadsFact access={access} />
        <FolderFacts access={access} servers={servers} />
        <BetweenFact access={access} />
        {unable ? (
          <Fact icon={TriangleAlert}>{t("jobs.new.problem", { problem: unable })}</Fact>
        ) : (
          uses && <Fact icon={Gauge}>{uses}</Fact>
        )}
        <Fact icon={CirclePause}>{t("jobs.new.end", { name })}</Fact>
      </ul>
      {jobs.some(({ when }) => when.times.length > 0 || when.first) && <WhoseClock />}
      {problem && <p role="alert">{problem}</p>}
      {elsewhere && <p>{t("there.pressedThere", { place: elsewhere })}</p>}
      <div className="flex flex-wrap gap-2">
        {!elsewhere && (
          <Button type="button" variant="solid" data-pane-action disabled={busy} onClick={() => onAnswer(true)}>
            {t("jobs.new.create", { name })}
          </Button>
        )}
        <Button type="button" data-pane-action disabled={busy} onClick={() => onAnswer(false)}>
          {t("jobs.new.notNow")}
        </Button>
        {!elsewhere && <ConnectButton may={access.may} sources={sources} />}
      </div>
    </section>
  );
}
