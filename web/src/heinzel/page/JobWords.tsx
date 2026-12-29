// One thing a Heinzel does by itself, as a person changes it: what, when, and how it tells them. What hardly anybody
// changes (its short name, how long it thinks) is behind one more press.
import { ChevronRight } from "lucide-react";
import { type ReactNode, useId } from "react";
import { StableInput, StableSelect, StableTextarea } from "@/components/StableInput";
import { Switch } from "@/components/ui/switch";
import { type HeinzelJob, type JobWhen, type Tell, type Thinking, WEEKDAYS, type Weekday } from "@/heinzel/jobs/types";
import { everyDay, onWorkdays, usualWords, WORKDAYS } from "@/heinzel/jobs/when";
import { useSkills } from "@/heinzel/skills/queries";
import { SkillAway } from "@/heinzel/skills/SkillAway";
import { SkillNeeds } from "@/heinzel/skills/SkillNeeds";
import { t } from "@/i18n";

/** As long as a job's text and its name may be: `MAX_TASK` and `title` in `_job_models.py`. */
const MAX_TASK = 6000;
const MAX_TITLE = 80;
const MORNING = "07:00";
const FIELD = "min-h-11 rounded-lg border border-border bg-input px-3 py-2 text-base sm:text-sm";
const RHYTHMS = ["day", "weekdays", "week", "hour"] as const;
type Rhythm = (typeof RHYTHMS)[number] | "other";
const TELLS: readonly Tell[] = ["every-time", "needs-you", "never"];
const THINKING: readonly Thinking[] = ["quick", "normal", "thorough"];

/** Once a week is a choice here; other times that somebody said in the chat stay as they are. */
function rhythmIn({ times, days, every_minutes: every, first }: JobWhen): Rhythm {
  if (every === 60 && first === null) return "hour";
  if (every !== null || times.length !== 1) return "other";
  if (days.length === 1) return "week";
  return everyDay(days) ? "day" : onWorkdays(days) ? "weekdays" : "other";
}

function whenFor(rhythm: Rhythm, before: JobWhen, more: { time?: string; day?: Weekday } = {}): JobWhen {
  if (rhythm === "other") return before;
  const always = { first: null, last: null, but: before.but };
  if (rhythm === "hour") return { ...always, times: [], days: [], every_minutes: 60 };
  const days = rhythm === "week" ? [more.day ?? before.days[0] ?? "mon"] : rhythm === "weekdays" ? WORKDAYS : [];
  return { ...always, times: [more.time ?? before.times[0] ?? MORNING], days, every_minutes: null };
}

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

/** The skill whose steps each run goes by; nothing to choose before there is one. */
function SkillChoice({
  sessionId,
  job,
  name,
  onChange,
}: {
  sessionId: string;
  job: HeinzelJob;
  name: string;
  onChange: (change: Partial<HeinzelJob>, typing: boolean) => void;
}) {
  const all = useSkills().data?.skills;
  const skills = (all ?? []).filter((one) => one.state === "on");
  if (skills.length === 0 && !job.skill) return null;
  const its = skills.find((one) => one.name === job.skill);
  // One that is gone by now stays named, and the line below says so. All in one list, by their keys: when it is back the
  // browser keeps the very option it has chosen, and does not fall back to "None".
  const named = job.skill && !its ? [{ name: job.skill, title: job.skill }, ...skills] : skills;
  const off = its?.users.some((one) => one.heinzel === sessionId && one.off) ?? false;
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <Field label={t("jobs.field.skill")}>
        {(id) => (
          <StableSelect
            id={id}
            value={job.skill ?? ""}
            onValue={(value) => onChange({ skill: value || null }, false)}
            className={FIELD}
          >
            <option value="">{t("jobs.field.skill.none")}</option>
            {named.map((one) => (
              <option key={one.name} value={one.name}>
                {one.title}
              </option>
            ))}
          </StableSelect>
        )}
      </Field>
      {all && job.skill && (off || !its) && (
        <SkillAway sessionId={sessionId} name={name} skill={job.skill} title={its?.title} off={off} />
      )}
    </div>
  );
}

export function JobWords({
  sessionId,
  job,
  name,
  missing = false,
  onChange,
  onLeave,
}: {
  sessionId: string;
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
  const rhythm = rhythmIn(job.when);
  const timed = rhythm !== "hour" && rhythm !== "other";
  return (
    <div className="flex flex-col gap-3">
      <Field label={t("page.self.what", { name })}>
        {(id) => (
          <StableTextarea
            id={id}
            value={job.task}
            maxLength={MAX_TASK}
            rows={2}
            grows
            aria-invalid={missing || undefined}
            aria-describedby={missing ? problem : undefined}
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
              {rhythm === "other" && <option value="other">{usualWords(job.when)}</option>}
              {RHYTHMS.map((one) => (
                <option key={one} value={one}>
                  {t(`page.self.when.${one}`)}
                </option>
              ))}
            </StableSelect>
          )}
        </Field>
        {rhythm === "week" && (
          <Field label={t("page.self.day")}>
            {(id) => (
              <StableSelect
                id={id}
                value={job.when.days[0] ?? "mon"}
                onValue={(day) => onChange({ when: whenFor(rhythm, job.when, { day: day as Weekday }) }, false)}
                className={FIELD}
              >
                {WEEKDAYS.map((day) => (
                  <option key={day} value={day}>
                    {t(`jobs.days.${day}`)}
                  </option>
                ))}
              </StableSelect>
            )}
          </Field>
        )}
        {timed && (
          <Field label={t("jobs.field.time")}>
            {(id) => (
              <StableInput
                id={id}
                type="time"
                value={job.when.times[0] ?? MORNING}
                // An emptied field names no time: the one before stays until there is another.
                onValue={(time) => time && onChange({ when: whenFor(rhythm, job.when, { time }) }, true)}
                onBlur={onLeave}
                className={`${FIELD} w-32`}
              />
            )}
          </Field>
        )}
        <Field label={t("page.self.tells")}>
          {(id) => (
            <StableSelect
              id={id}
              value={job.tell}
              onValue={(tell) => onChange({ tell: tell as Tell }, false)}
              className={FIELD}
            >
              {TELLS.map((tell) => (
                <option key={tell} value={tell}>
                  {t(`page.self.tells.${tell}`, { name })}
                </option>
              ))}
            </StableSelect>
          )}
        </Field>
        <SkillChoice sessionId={sessionId} job={job} name={name} onChange={onChange} />
      </div>
      <SkillNeeds skill={job.skill} />
      <div className="flex min-h-11 items-center gap-3">
        <Switch
          labelledBy={today}
          on={job.today}
          disabled={false}
          onToggle={() => onChange({ today: !job.today }, false)}
        />
        <span id={today}>{t("page.self.today")}</span>
      </div>
      <details className="group">
        <summary className="flex min-h-11 w-fit cursor-pointer list-none items-center gap-1.5 text-muted-foreground [&::-webkit-details-marker]:hidden">
          <ChevronRight aria-hidden className="size-4 group-open:rotate-90" />
          {t("page.self.rare")}
        </summary>
        <div className="flex flex-wrap gap-3 pt-1">
          <Field label={t("page.self.name")}>
            {(id) => (
              <StableInput
                id={id}
                value={job.title}
                maxLength={MAX_TITLE}
                autoComplete="off"
                onValue={(title) => onChange({ title }, true)}
                onBlur={onLeave}
                className={FIELD}
              />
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
                <option value="">{t("intelligence.level.auto")}</option>
                {THINKING.map((one) => (
                  <option key={one} value={one}>
                    {t(`jobs.field.thinking.${one}`)}
                  </option>
                ))}
              </StableSelect>
            )}
          </Field>
        </div>
      </details>
    </div>
  );
}
