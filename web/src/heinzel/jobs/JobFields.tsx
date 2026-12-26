// A job as a person writes it: a name, a text box and a time in plain words, and how it tells them (ADR 0194). The
// choices are the few that a first job needs; a job that runs at other times keeps them as a choice of its own.
import { type ReactNode, useId } from "react";
import { StableInput, StableSelect, StableTextarea } from "@/components/StableInput";
import { t } from "@/i18n";
import { Switch } from "@/layout/SettingControls";
import type { HeinzelJob, JobWhen, Tell, Thinking } from "./types";
import { everyDay, onWorkdays, WORKDAYS, whenWords } from "./when";

/** As long as a job's text and its name may be: `MAX_TASK` and `title` in `_job_models.py`. */
const MAX_TASK = 6000;
const MAX_TITLE = 80;
const MORNING = "07:00";
const FIELD = "min-h-11 rounded-lg border border-border bg-input px-3 py-2 text-sm";

type Rhythm = "hour" | "day" | "weekdays" | "other";
const RHYTHMS = ["hour", "day", "weekdays"] as const;

const ALWAYS = { first: null, last: null };

export function rhythmOf({ times, days, every_minutes: every, first }: JobWhen): Rhythm {
  if (every === 60 && first === null) return "hour";
  if (every !== null || times.length !== 1) return "other";
  return everyDay(days) ? "day" : onWorkdays(days) ? "weekdays" : "other";
}

/** The job's times after another choice; the time of the day stays where there is one. */
function whenFor(rhythm: Rhythm, before: JobWhen, time = before.times[0] ?? MORNING): JobWhen {
  if (rhythm === "other") return before;
  if (rhythm === "hour") return { ...ALWAYS, times: [], days: [], every_minutes: 60 };
  return { ...ALWAYS, times: [time], days: rhythm === "weekdays" ? WORKDAYS : [], every_minutes: null };
}

const TELLS: readonly Tell[] = ["every-time", "needs-you", "never"];
const THINKING: readonly Thinking[] = ["quick", "normal", "thorough"];

function Field({ label, children }: { label: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-xs font-medium text-muted-foreground">
        {label}
      </label>
      {children(id)}
    </div>
  );
}

export function JobFields({
  job,
  name,
  missing = false,
  onChange,
  onLeave,
}: {
  job: HeinzelJob;
  name: string;
  /** The text box is empty where it must not be. */
  missing?: boolean;
  /** `typing`: more letters may follow at once. */
  onChange: (change: Partial<HeinzelJob>, typing: boolean) => void;
  onLeave?: () => void;
}) {
  const problem = useId();
  const today = useId();
  const rhythm = rhythmOf(job.when);
  return (
    <div className="flex flex-col gap-3">
      <Field label={t("jobs.field.task", { name })}>
        {(id) => (
          <StableTextarea
            id={id}
            value={job.task}
            maxLength={MAX_TASK}
            rows={2}
            grows
            aria-invalid={missing || undefined}
            aria-describedby={missing ? problem : undefined}
            placeholder={t("jobs.field.taskHint")}
            onValue={(task) => onChange({ task }, true)}
            onBlur={onLeave}
            className={`${FIELD} resize-none`}
          />
        )}
      </Field>
      {missing && (
        <p id={problem} className="text-xs font-medium">
          {t("jobs.field.needTask")}
        </p>
      )}
      <div className="flex flex-wrap gap-3">
        <Field label={t("jobs.field.when")}>
          {(id) => (
            <StableSelect
              id={id}
              value={rhythm}
              onValue={(value) => onChange({ when: whenFor(value as Rhythm, job.when) }, false)}
              className={FIELD}
            >
              {rhythm === "other" && <option value="other">{whenWords(job.when)}</option>}
              {RHYTHMS.map((one) => (
                <option key={one} value={one}>
                  {t(`jobs.field.when.${one}`)}
                </option>
              ))}
            </StableSelect>
          )}
        </Field>
        {(rhythm === "day" || rhythm === "weekdays") && (
          <Field label={t("jobs.field.time")}>
            {(id) => (
              <StableInput
                id={id}
                type="time"
                value={job.when.times[0] ?? MORNING}
                // An emptied field names no time: the one before stays until there is another.
                onValue={(time) => time && onChange({ when: whenFor(rhythm, job.when, time) }, true)}
                onBlur={onLeave}
                className={`${FIELD} w-32`}
              />
            )}
          </Field>
        )}
        <Field label={t("jobs.field.tell")}>
          {(id) => (
            <StableSelect
              id={id}
              value={job.tell}
              onValue={(tell) => onChange({ tell: tell as Tell }, false)}
              className={FIELD}
            >
              {TELLS.map((tell) => (
                <option key={tell} value={tell}>
                  {t(`jobs.field.tell.${tell}`)}
                </option>
              ))}
            </StableSelect>
          )}
        </Field>
        <Field label={t("jobs.field.thinking")}>
          {(id) => (
            <StableSelect
              id={id}
              value={job.thinking ?? ""}
              onValue={(value) => onChange({ thinking: (value || null) as Thinking | null }, false)}
              className={FIELD}
            >
              <option value="">{t("jobs.field.thinking.auto")}</option>
              {THINKING.map((one) => (
                <option key={one} value={one}>
                  {t(`jobs.field.thinking.${one}`)}
                </option>
              ))}
            </StableSelect>
          )}
        </Field>
      </div>
      <div className="flex min-h-11 items-center gap-3">
        <Switch
          labelledBy={today}
          on={job.today}
          disabled={false}
          onToggle={() => onChange({ today: !job.today }, false)}
        />
        <span id={today}>{t("jobs.field.today")}</span>
      </div>
      <Field label={t("jobs.field.title")}>
        {(id) => (
          <StableInput
            id={id}
            value={job.title}
            maxLength={MAX_TITLE}
            autoComplete="off"
            placeholder={t("jobs.field.titleHint")}
            onValue={(title) => onChange({ title }, true)}
            onBlur={onLeave}
            className={FIELD}
          />
        )}
      </Field>
    </div>
  );
}
