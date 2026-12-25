// The card of a new Heinzel in the chat: how it looks, its name, what it is there for, when it works, how it tells you
// and what it may use. One press makes it; nothing on the card can be changed, and its prompts can be read in place. What stands after the press says what
// hz knows: the first run, the next one, and the way to its page.
import {
  ArrowRight,
  Bell,
  BellOff,
  CalendarDays,
  Clock,
  FileText,
  Folder,
  ListTodo,
  type LucideIcon,
  Mail,
  ShieldCheck,
  Sun,
} from "lucide-react";
import { useId } from "react";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { appearanceLook } from "@/heinzel/look";
import { t } from "@/i18n";
import { accessOf, createdWords, type NewHeinzel, timeWords } from "./access";
import { useHeinzelJobs } from "./queries";
import type { DataKind } from "./types";
import { seen, shortFolder } from "./words";

const DATA_ICON: Record<DataKind, LucideIcon> = {
  mail: Mail,
  calendar: CalendarDays,
  "work-items": ListTodo,
  documents: FileText,
};
const FRAME = "flex min-w-0 flex-col gap-3 rounded-lg border bg-card p-4 text-sm";

function Fact({ icon: Icon, children }: { icon: LucideIcon; children: string }) {
  return (
    <li className="flex items-start gap-2.5">
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-icon" />
      <span className="min-w-0 [overflow-wrap:anywhere]">{children}</span>
    </li>
  );
}

export function NewHeinzelCard({
  heinzel,
  home,
  busy,
  problem,
  onAnswer,
}: {
  heinzel: NewHeinzel;
  home?: string;
  busy: boolean;
  /** Why the last press did not count, in hz's words. */
  problem?: string | null;
  onAnswer: (yes: boolean) => void;
}) {
  const title = useId();
  const { name, role, appearance, jobs } = heinzel;
  const access = accessOf(heinzel);
  const today = jobs.some((job) => job.today);
  // Who shows its report on Today needs no line about the notifications it does not send.
  const tells = [...new Set(jobs.map(({ tell }) => tell))].filter((tell) => !(today && tell === "never"));
  return (
    <section aria-labelledby={title} className={`${FRAME} border-warn`}>
      <div className="flex items-center gap-4">
        <HeinzelAvatar view="full" {...appearanceLook(appearance)} className="h-24 w-auto shrink-0" />
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <p className="text-xs text-muted-foreground">{t("jobs.new.kind")}</p>
          <h3 id={title} className="text-lg font-semibold [overflow-wrap:anywhere]">
            {name}
          </h3>
          <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{role}</p>
        </div>
      </div>
      <hr className="border-border" />
      <ul className="flex flex-col gap-2">
        {jobs.map((job) => (
          <Fact key={job.job_id} icon={Clock}>
            {timeWords(job, jobs.length === 1)}
          </Fact>
        ))}
        {today && <Fact icon={Sun}>{t("jobs.new.today")}</Fact>}
        {tells.map((tell) => (
          <Fact key={tell} icon={tell === "never" ? BellOff : Bell}>
            {t(`jobs.new.tell.${tell}`)}
          </Fact>
        ))}
        {access.length === 0 && <Fact icon={ShieldCheck}>{t("jobs.new.noAccess")}</Fact>}
        {access.map((one) =>
          one.kind === "read" ? (
            <Fact key={one.data} icon={DATA_ICON[one.data]}>
              {t(`jobs.access.${one.data}`)}
            </Fact>
          ) : (
            <Fact key={one.folder} icon={Folder}>
              {t("jobs.access.folder", { folder: seen(shortFolder(one.folder, home)) })}
            </Fact>
          ),
        )}
      </ul>
      {access.length > 0 && <p className="text-xs text-muted-foreground">{t("jobs.new.waits")}</p>}
      {jobs.length > 0 && (
        <details className="text-muted-foreground">
          <summary className="w-fit cursor-pointer py-1 text-xs pointer-coarse:py-3.5">{t("jobs.new.told")}</summary>
          {jobs.map((job) => (
            <div key={job.job_id} className="border-l-2 border-border pl-3">
              {jobs.length > 1 && <p className="font-medium">{job.title}</p>}
              <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">
                {job.task.split("\n").map(seen).join("\n")}
              </p>
            </div>
          ))}
        </details>
      )}
      {problem && <p role="alert">{problem}</p>}
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="solid" data-pane-action disabled={busy} onClick={() => onAnswer(true)}>
          {t("jobs.new.create", { name })}
        </Button>
        <Button type="button" data-pane-action disabled={busy} onClick={() => onAnswer(false)}>
          {t("jobs.new.notNow")}
        </Button>
      </div>
    </section>
  );
}

/** hz has made it: read from the new Heinzel itself, so the sentence follows its first run. */
export function CreatedHeinzel({ sessionId, heinzel }: { sessionId: string; heinzel: NewHeinzel }) {
  const jobs = useHeinzelJobs(sessionId).data;
  return (
    <div className={`${FRAME} border-border`}>
      <div className="flex items-center gap-3">
        <HeinzelAvatar
          view="bust"
          {...appearanceLook(heinzel.appearance)}
          className="size-10 shrink-0 overflow-hidden"
        />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <p className="font-semibold [overflow-wrap:anywhere]">{heinzel.name}</p>
          <p role="status" className="[overflow-wrap:anywhere]">
            {jobs ? createdWords(jobs) : t("jobs.new.justCreated")}
          </p>
        </div>
      </div>
      <PaneActions className="mt-0">
        <PaneAction icon={ArrowRight} to={`/heinzel/${sessionId}`}>
          {t("jobs.new.page", { name: heinzel.name })}
        </PaneAction>
      </PaneActions>
    </div>
  );
}
