// The first three steps of the form: what the job is, when it runs and tells, and what it may do without asking.
import { CalendarClock, Hand, Plus, Repeat, X } from "lucide-react";
import { type ReactNode, useId } from "react";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import {
  codesOf,
  type Draft,
  type DraftCommand,
  type DraftFolder,
  emptyCommand,
  emptyFolder,
  exampleOf,
  examplesFor,
  jobOf,
  keepOf,
  problemsOf,
} from "./draft";
import { lasting } from "./MayList";
import { DATA_KINDS, type DataKind, SHOWN_KINDS, type Tell, WEEKDAYS } from "./types";
import { whenWords } from "./when";
import { plainTyping, readWords, seen } from "./words";

type StepProps = {
  draft: Draft;
  /** The kinds of data a job can read here. */
  readable: readonly DataKind[];
  /** What is missing, by field; empty until the person asked for the next step. */
  problems: Record<string, string>;
  /** With a place, the keyboard goes there: to a field that was just added, or, after a removal, to what adds one. */
  onChange: (next: Draft, place?: string) => void;
};

const inputClass =
  "min-h-11 w-full min-w-0 rounded-lg border border-border bg-input px-3 py-2 text-sm aria-invalid:border-2 aria-invalid:border-bad";
const chipClass =
  "flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-lg border border-border px-3 text-sm has-checked:border-primary has-checked:bg-primary has-checked:text-primary-foreground has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring";

/** A label, its field and, when something is missing, the sentence that says what. */
function Field({
  label,
  help,
  problem,
  children,
}: {
  label: string;
  help?: string;
  problem?: string;
  children: (field: { id: string; "aria-describedby"?: string; "aria-invalid"?: true }) => ReactNode;
}) {
  const id = useId();
  const described = [help && `${id}-help`, problem && `${id}-problem`].filter(Boolean).join(" ");
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      {children({
        id,
        ...(described ? { "aria-describedby": described } : {}),
        ...(problem ? { "aria-invalid": true } : {}),
      })}
      {help && (
        <p id={`${id}-help`} className="text-xs text-muted-foreground">
          {help}
        </p>
      )}
      {problem && (
        <p id={`${id}-problem`} className="text-xs font-medium">
          {problem}
        </p>
      )}
    </div>
  );
}

export function WhatStep({ draft, readable, problems, onChange }: StepProps) {
  const examples = useId();
  return (
    <>
      <Field label={t("jobs.form.title")} problem={problems.title}>
        {(field) => (
          <input
            {...field}
            value={draft.title}
            maxLength={80}
            autoComplete="off"
            placeholder={t("jobs.form.titleHint")}
            onChange={(event) => onChange({ ...draft, title: event.target.value })}
            className={inputClass}
          />
        )}
      </Field>
      <Field label={t("jobs.form.task")} help={t("jobs.form.taskHelp")} problem={problems.task}>
        {(field) => (
          <textarea
            {...field}
            value={draft.task}
            maxLength={6000}
            rows={6}
            onChange={(event) => onChange({ ...draft, task: event.target.value })}
            className={inputClass}
          />
        )}
      </Field>
      {!draft.title && !draft.task && (
        <div className="flex flex-col gap-2">
          <p id={examples} className="text-xs text-muted-foreground">
            {t("jobs.form.examples")}
          </p>
          <ul aria-labelledby={examples} className="flex flex-wrap gap-2">
            {examplesFor(readable).map((example) => (
              <li key={example}>
                <Button type="button" data-pane-action onClick={() => onChange(exampleOf(example, draft))}>
                  {t(`jobs.example.${example}`)}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}

/** "Every day" inside a sentence; a weekday keeps its capital. */
const inSentence = (words: string) => words.replace(/^(Every|Weekdays|Weekends)/, (word) => word.toLowerCase());

const TELLS: readonly Tell[] = ["needs-you", "every-time", "never"];

export function WhenStep({ draft, problems, onChange }: StepProps) {
  const group = useId();
  const setTime = (at: number, value: string) =>
    onChange({ ...draft, times: draft.times.map((time, index) => (index === at ? value : time)) });
  return (
    <>
      <SegmentedControl
        legend={t("jobs.form.when")}
        value={draft.how}
        onSelect={(how) => onChange({ ...draft, how })}
        selectOnArrow
        segments={[
          { value: "times", label: t("jobs.form.when.times"), icon: CalendarClock },
          { value: "every", label: t("jobs.form.when.every"), icon: Repeat },
          { value: "asked", label: t("jobs.form.when.asked"), icon: Hand },
        ]}
      />
      {draft.how === "times" && (
        <>
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-medium">{t("jobs.form.days")}</legend>
            <div className="grid grid-cols-4 gap-2 sm:grid-cols-7">
              {WEEKDAYS.map((day) => (
                <label key={day} className={chipClass}>
                  <input
                    type="checkbox"
                    className="sr-only"
                    checked={draft.days.includes(day)}
                    onChange={(event) =>
                      onChange({
                        ...draft,
                        days: WEEKDAYS.filter((one) => (one === day ? event.target.checked : draft.days.includes(one))),
                      })
                    }
                  />
                  <span aria-hidden>{t(`jobs.day.${day}`)}</span>
                  <span className="sr-only">{t(`jobs.days.${day}`)}</span>
                </label>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">{t("jobs.form.daysHelp")}</p>
          </fieldset>
          <fieldset
            className="flex flex-col gap-2"
            aria-describedby={problems.times ? `${group}-times` : undefined}
            data-invalid={problems.times ? "" : undefined}
          >
            <legend className="mb-1 text-sm font-medium">{t("jobs.form.times")}</legend>
            <ul className="flex flex-wrap gap-2">
              {draft.times.map((time, index) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: a time is its place; the value changes while typing
                <li key={index} className="flex items-center gap-1">
                  <input
                    type="time"
                    data-place={`time-${index}`}
                    aria-label={t("jobs.form.time", { number: index + 1 })}
                    value={time}
                    onChange={(event) => setTime(index, event.target.value)}
                    className={cn(inputClass, "w-32")}
                  />
                  {draft.times.length > 1 && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      data-pane-action
                      aria-label={t("jobs.form.timeRemove", {
                        time: time || t("jobs.form.time", { number: index + 1 }),
                      })}
                      title={t("jobs.form.timeRemove", { time: time || t("jobs.form.time", { number: index + 1 }) })}
                      onClick={() =>
                        onChange({ ...draft, times: draft.times.filter((_, at) => at !== index) }, "time-add")
                      }
                    >
                      <X aria-hidden />
                    </Button>
                  )}
                </li>
              ))}
            </ul>
            {draft.times.length < 24 && (
              <Button
                type="button"
                data-pane-action
                data-place="time-add"
                className="self-start"
                onClick={() => onChange({ ...draft, times: [...draft.times, ""] }, `time-${draft.times.length}`)}
              >
                <Plus aria-hidden />
                {t("jobs.form.timeAdd")}
              </Button>
            )}
            {problems.times && (
              <p id={`${group}-times`} className="text-xs font-medium">
                {problems.times}
              </p>
            )}
          </fieldset>
        </>
      )}
      {draft.how === "every" && (
        <Field label={t("jobs.form.every")} help={t("jobs.form.everyHelp")} problem={problems.every}>
          {(field) => (
            <input
              {...field}
              type="number"
              inputMode="numeric"
              min={5}
              max={1440}
              value={draft.every}
              onChange={(event) => onChange({ ...draft, every: event.target.value })}
              className={cn(inputClass, "w-32")}
            />
          )}
        </Field>
      )}
      {draft.how === "asked" && <p className="text-sm text-muted-foreground">{t("jobs.form.askedHelp")}</p>}
      {draft.how !== "asked" && Object.keys(problemsOf(draft, 1)).length === 0 && (
        <p role="status" className="text-sm">
          {t("jobs.form.so", { when: inSentence(whenWords(jobOf(draft).when)) })}
        </p>
      )}
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-medium">{t("jobs.form.tell")}</legend>
        {TELLS.map((tell) => (
          <label
            key={tell}
            className="flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border border-border px-3 text-sm has-checked:border-primary has-checked:bg-primary/10"
          >
            <input
              type="radio"
              name={`${group}-tell`}
              checked={draft.tell === tell}
              onChange={() => onChange({ ...draft, tell })}
            />
            {t(`jobs.form.tell.${tell}`)}
          </label>
        ))}
        <p className="text-xs text-muted-foreground">{t("jobs.form.tellHelp")}</p>
      </fieldset>
    </>
  );
}

/** How hz reads the typed line: each word in a box of its own, so that a missing quote is seen. */
function Words({ line }: { line: string }) {
  const { words, problem, literal } = readWords(line);
  if (problem || words.length === 0) return null;
  return (
    <div className="flex flex-col gap-1">
      <p className="text-xs text-muted-foreground">{t("jobs.form.words")}</p>
      <ol className="flex flex-wrap gap-1">
        {words.map((word, index) => (
          <li
            // biome-ignore lint/suspicious/noArrayIndexKey: a word is its place in the line
            key={index}
            className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-xs whitespace-pre-wrap [overflow-wrap:anywhere]"
          >
            {seen(word)}
          </li>
        ))}
      </ol>
      {literal && <p className="text-xs text-warn">{t("jobs.form.literal")}</p>}
    </div>
  );
}

const LIMITS = [30, 60, 120, 300, 600];

/** What of the folded part is not as usual: the fold says that something is there. */
function moreSet(command: DraftCommand): string {
  const set = [
    command.reading.trim() && t("jobs.form.more.reading"),
    codesOf(command.codes).join() !== "0" && t("jobs.form.more.codes"),
    keepOf(command.keep).length > 0 && t("jobs.form.more.keep"),
    command.timeout !== 60 && t("jobs.form.more.timeout"),
  ].filter(Boolean);
  return set.length ? t("jobs.form.moreSet", { set: set.join(", ") }) : t("jobs.form.more");
}

function CommandFields({
  command,
  number,
  problems,
  onChange,
  onRemove,
}: {
  command: DraftCommand;
  number: number;
  problems: Record<string, string>;
  onChange: (next: DraftCommand) => void;
  onRemove: () => void;
}) {
  const { key } = command;
  const folded = problems[`${key}:codes`] || problems[`${key}:keep`];
  return (
    <li className="flex min-w-0 flex-col gap-3 border-l-2 border-border pl-3">
      <Field label={t("jobs.form.says")} problem={problems[`${key}:says`]}>
        {(field) => (
          <input
            {...field}
            data-place={key}
            value={command.says}
            maxLength={120}
            autoComplete="off"
            placeholder={t("jobs.form.saysHint")}
            onChange={(event) => onChange({ ...command, says: event.target.value })}
            className={inputClass}
          />
        )}
      </Field>
      <Field label={t("jobs.form.line")} problem={problems[`${key}:line`]}>
        {(field) => (
          <input
            {...field}
            value={command.line}
            autoComplete="off"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            placeholder={t("jobs.form.lineHint")}
            onChange={(event) => onChange({ ...command, line: plainTyping(event.target.value) })}
            className={cn(inputClass, "font-mono")}
          />
        )}
      </Field>
      <Words line={command.line} />
      <details open={folded ? true : undefined}>
        <summary className="min-h-11 cursor-pointer content-center text-sm">{moreSet(command)}</summary>
        <div className="flex flex-col gap-3 pt-1">
          <Field label={t("jobs.form.reading")} help={t("jobs.form.readingHelp")}>
            {(field) => (
              <textarea
                {...field}
                value={command.reading}
                maxLength={800}
                rows={2}
                onChange={(event) => onChange({ ...command, reading: event.target.value })}
                className={inputClass}
              />
            )}
          </Field>
          <Field label={t("jobs.form.keep")} help={t("jobs.form.keepHelp")} problem={problems[`${key}:keep`]}>
            {(field) => (
              <input
                {...field}
                value={command.keep}
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                onChange={(event) => onChange({ ...command, keep: event.target.value })}
                className={cn(inputClass, "font-mono")}
              />
            )}
          </Field>
          <Field label={t("jobs.form.codes")} help={t("jobs.form.codesHelp")} problem={problems[`${key}:codes`]}>
            {(field) => (
              <input
                {...field}
                value={command.codes}
                inputMode="text"
                autoComplete="off"
                onChange={(event) => onChange({ ...command, codes: event.target.value })}
                className={cn(inputClass, "font-mono")}
              />
            )}
          </Field>
          <Field label={t("jobs.form.timeout")}>
            {(field) => (
              <select
                {...field}
                value={command.timeout}
                onChange={(event) => onChange({ ...command, timeout: Number(event.target.value) })}
                className={inputClass}
              >
                {[...new Set([...LIMITS, command.timeout])]
                  .sort((a, b) => a - b)
                  .map((seconds) => (
                    <option key={seconds} value={seconds}>
                      {lasting(seconds)}
                    </option>
                  ))}
              </select>
            )}
          </Field>
          <p className="text-xs text-muted-foreground">
            {t("jobs.form.dates", { today: "{today}", yesterday: "{yesterday}" })}
          </p>
        </div>
      </details>
      <Button
        type="button"
        data-pane-action
        className="self-start"
        aria-label={t("jobs.form.commandRemoveLabel", { says: command.says || String(number) })}
        onClick={onRemove}
      >
        <X aria-hidden />
        {t("jobs.form.commandRemove")}
      </Button>
    </li>
  );
}

export function MayStep({ draft, readable, problems, onChange }: StepProps) {
  // A kind the job names stays in sight even when no job can read it any more, so that it can be taken out.
  const kinds = SHOWN_KINDS.filter((kind) => readable.includes(kind) || draft.reads.includes(kind));
  const setFolder = (key: string, change: (folder: DraftFolder) => DraftFolder, place?: string) =>
    onChange(
      {
        ...draft,
        // The last command of a folder takes the folder with it.
        folders: draft.folders
          .map((folder) => (folder.key === key ? change(folder) : folder))
          .filter((folder) => folder.commands.length > 0),
      },
      place,
    );
  return (
    <>
      <p className="text-sm text-muted-foreground">{t("jobs.form.mayHelp")}</p>
      {kinds.length > 0 && (
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-sm font-medium">{t("jobs.form.reads")}</legend>
          <div className="grid grid-cols-2 gap-2">
            {kinds.map((kind) => (
              <label key={kind} className={chipClass}>
                <input
                  type="checkbox"
                  className="sr-only"
                  checked={draft.reads.includes(kind)}
                  onChange={(event) =>
                    onChange({
                      ...draft,
                      reads: DATA_KINDS.filter((one) =>
                        one === kind ? event.target.checked : draft.reads.includes(one),
                      ),
                    })
                  }
                />
                {t(`jobs.form.read.${kind}`)}
              </label>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">{t("jobs.form.readsHelp")}</p>
        </fieldset>
      )}
      {draft.folders.map((folder) => (
        <fieldset key={folder.key} className="flex min-w-0 flex-col gap-3 rounded-lg border border-border p-3">
          <legend className="px-1 text-sm font-medium">{t("jobs.form.commands")}</legend>
          <Field
            label={t("jobs.form.folder")}
            help={t("jobs.form.folderHelp")}
            problem={problems[`${folder.key}:folder`]}
          >
            {(field) => (
              <input
                {...field}
                data-place={folder.key}
                value={folder.folder}
                maxLength={1000}
                autoComplete="off"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                onChange={(event) => setFolder(folder.key, (one) => ({ ...one, folder: event.target.value }))}
                className={cn(inputClass, "font-mono")}
              />
            )}
          </Field>
          <ol className="flex flex-col gap-5">
            {folder.commands.map((command, index) => (
              <CommandFields
                key={command.key}
                command={command}
                number={index + 1}
                problems={problems}
                onChange={(next) =>
                  setFolder(folder.key, (one) => ({
                    ...one,
                    commands: one.commands.map((old) => (old.key === next.key ? next : old)),
                  }))
                }
                onRemove={() =>
                  setFolder(
                    folder.key,
                    (one) => ({ ...one, commands: one.commands.filter((old) => old.key !== command.key) }),
                    folder.commands.length > 1 ? `${folder.key}-add` : "folder-add",
                  )
                }
              />
            ))}
          </ol>
          {folder.commands.length < 40 && (
            <Button
              type="button"
              data-pane-action
              data-place={`${folder.key}-add`}
              className="self-start"
              onClick={() => {
                const added = emptyCommand();
                setFolder(folder.key, (one) => ({ ...one, commands: [...one.commands, added] }), added.key);
              }}
            >
              <Plus aria-hidden />
              {t("jobs.form.commandAdd")}
            </Button>
          )}
        </fieldset>
      ))}
      {draft.folders.length === 0 && <p className="text-xs text-muted-foreground">{t("jobs.form.commandsHelp")}</p>}
      {draft.folders.length < 10 && (
        <Button
          type="button"
          data-pane-action
          data-place="folder-add"
          className="self-start"
          onClick={() => {
            const added = emptyFolder();
            onChange({ ...draft, folders: [...draft.folders, added] }, added.key);
          }}
        >
          <Plus aria-hidden />
          {t(draft.folders.length ? "jobs.form.folderAdd" : "jobs.form.commandFirst")}
        </Button>
      )}
    </>
  );
}
