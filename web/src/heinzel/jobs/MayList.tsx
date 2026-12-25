// All a job may do without asking again, word for word: each folder with its commands, each kind of data. Nothing is
// cut and nothing is folded away, because a yes is a yes to exactly this list (ADR 0194).
import { type ReactNode, useId } from "react";
import { Badge } from "@/components/ui/card";
import { t } from "@/i18n";
import { type CommandEntry, dropped, type MayGroup, type Standing, sorted } from "./may";
import type { HeinzelJob, JobCommand } from "./types";
import { together } from "./when";
import { asLine, seen, shortFolder } from "./words";

/** "1 minute", "90 seconds". */
export function lasting(seconds: number): string {
  if (seconds % 60 === 0) {
    const count = seconds / 60;
    return count === 1 ? t("jobs.ask.minute") : t("jobs.ask.minutes", { count });
  }
  return seconds === 1 ? t("jobs.ask.second") : t("jobs.ask.seconds", { count: seconds });
}

function Mark({ standing }: { standing: Standing }) {
  if (standing === "kept") return null;
  return (
    <Badge tone="primary" className="ml-2 align-middle">
      {t(standing === "new" ? "jobs.ask.isNew" : "jobs.ask.isChanged")}
    </Badge>
  );
}

/** What else belongs to a command, in quiet words and only where it says something. */
function Notes({ command, stops }: { command: JobCommand; stops: boolean }) {
  const notes: string[] = [];
  if (command.reading) notes.push(t("jobs.ask.reading", { reading: command.reading }));
  if (command.argv.includes("{today}")) notes.push(t("jobs.ask.today", { word: "{today}" }));
  if (command.argv.includes("{yesterday}")) notes.push(t("jobs.ask.yesterday", { word: "{yesterday}" }));
  if (command.keep.length) notes.push(t("jobs.ask.keep", { parts: command.keep.map(seen).join(", ") }));
  if (stops) notes.push(t("jobs.ask.stops", { time: lasting(command.timeout_seconds) }));
  if (command.codes.join() !== "0")
    notes.push(
      t(command.codes.length === 1 ? "jobs.ask.code" : "jobs.ask.codes", {
        codes: together(command.codes.map(String)),
      }),
    );
  return notes.map((note) => (
    <p key={note} className="text-xs text-muted-foreground [overflow-wrap:anywhere]">
      {note}
    </p>
  ));
}

function Commands({
  folder,
  home,
  entries,
  marks,
}: {
  folder: string;
  home: string | undefined;
  entries: CommandEntry[];
  marks: boolean;
}) {
  const title = useId();
  const short = shortFolder(folder, home);
  // The usual limit is said once, above them; a command with another one says its own.
  const limits = entries.map((entry) => entry.command.timeout_seconds);
  const often = (limit: number) => limits.filter((other) => other === limit).length;
  const usual = [...limits].sort((a, b) => often(b) - often(a) || a - b)[0] ?? 0;
  const shared = often(usual) > 1;
  return (
    <div className="flex flex-col gap-1">
      <p id={title} className="[overflow-wrap:anywhere]">
        {entries.length === 1
          ? t("jobs.ask.runOne", { folder: seen(short) })
          : t("jobs.ask.runMany", { count: entries.length, folder: seen(short) })}
      </p>
      {short !== folder && (
        <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">
          {t("jobs.ask.fullPath", { folder: seen(folder) })}
        </p>
      )}
      {shared && (
        <p className="text-xs text-muted-foreground">
          {t(often(usual) === limits.length ? "jobs.ask.stopsEach" : "jobs.ask.stopsOthers", { time: lasting(usual) })}
        </p>
      )}
      <ol aria-labelledby={title} className="flex flex-col gap-3 pt-1">
        {entries.map(({ command, standing }, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: the same command may stand there twice, and the list is fixed
          <li key={index} className="flex min-w-0 flex-col gap-1">
            <p className="font-medium [overflow-wrap:anywhere]">
              {command.says}
              {marks && <Mark standing={standing} />}
            </p>
            <code className="block w-full rounded-md bg-muted px-2 py-1.5 font-mono text-xs whitespace-pre-wrap [overflow-wrap:anywhere]">
              {seen(asLine(command.argv))}
            </code>
            <Notes command={command} stops={!shared || command.timeout_seconds !== usual} />
          </li>
        ))}
      </ol>
    </div>
  );
}

function Groups({ groups, home, marks = false }: { groups: MayGroup[]; home: string | undefined; marks?: boolean }) {
  return groups.map((group) =>
    group.kind === "commands" ? (
      <Commands key={group.key} folder={group.folder} home={home} entries={group.commands} marks={marks} />
    ) : (
      <div key={group.key}>
        <p>
          {t("jobs.ask.read", { kind: t(`data.kind.${group.data}`) })}
          {marks && <Mark standing={group.standing} />}
        </p>
        <p className="text-xs text-muted-foreground">{t(`data.sees.${group.data}`, { ai: t("data.someAi") })}</p>
      </div>
    ),
  );
}

const Label = ({ children }: { children: ReactNode }) => (
  <p className="text-xs font-medium text-muted-foreground">{children}</p>
);

/** The list of one job; with `approved` it is a change: new first, then what is allowed already, then what goes. */
export function MayList({
  job,
  approved = null,
  home,
}: {
  job: HeinzelJob;
  approved?: HeinzelJob | null;
  home: string | undefined;
}) {
  if (!approved)
    return (
      <div className="flex flex-col gap-3">
        {job.may.length === 0 && <p>{t("jobs.ask.mayNothing")}</p>}
        <Groups groups={sorted(job, null).fresh} home={home} />
      </div>
    );
  const { fresh, kept } = sorted(job, approved);
  const gone = dropped(job, approved);
  return (
    <div className="flex flex-col gap-3">
      {job.may.length === 0 && <p>{t("jobs.ask.mayNothing")}</p>}
      <Groups groups={fresh} home={home} marks />
      {kept.length > 0 && <Label>{t("jobs.ask.allowed")}</Label>}
      <Groups groups={kept} home={home} />
      {gone.length > 0 && <Label>{t("jobs.ask.dropped")}</Label>}
      <Groups groups={gone} home={home} />
    </div>
  );
}
