// The skills on a Heinzel's own page (ADR 0237), below the line that names them: what it can go by, when it last did, and
// a switch for each. There is nothing here before there is a skill.
import { ChevronRight } from "lucide-react";
import { useId } from "react";
import { useNavigate } from "react-router";
import { NavRow } from "@/components/ui/nav-row";
import { Switch } from "@/components/ui/switch";
import { momentWords } from "@/heinzel/jobs/when";
import { seen } from "@/heinzel/jobs/words";
import { reasonOf } from "@/heinzel/press";
import { Saving } from "@/heinzel/Saving";
import { t } from "@/i18n";
import { useCalendarZone } from "@/layout/agenda";
import { usePressSkill, useSkillsOf } from "./queries";
import { SKILLS, skillPath } from "./words";

export function HeinzelSkills({ sessionId, name }: { sessionId: string; name: string }) {
  const skills = useSkillsOf(sessionId);
  const press = usePressSkill();
  const navigate = useNavigate();
  const zone = useCalendarZone();
  const id = useId();
  if (skills.length === 0) return null;
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p className="text-muted-foreground">{t("skills.of.help", { name })}</p>
      <ul className="divide-y divide-border">
        {skills.map(({ skill, on, last }) => {
          const label = `${id}${skill.name}`;
          return (
            <li key={skill.name} className="flex min-h-11 items-center gap-3 py-2">
              <NavRow
                onClick={() => navigate(skillPath(skill.name))}
                className="-ml-2 min-w-0 flex-1 flex-col items-start justify-center gap-0 [overflow-wrap:anywhere]"
              >
                <span id={label}>{skill.title}</span>
                <span className="text-xs text-muted-foreground">{seen(skill.description)}</span>
                {last && (
                  <span className="text-xs text-muted-foreground">
                    {t("skills.of.last", { when: momentWords(last, zone) })}
                  </span>
                )}
              </NavRow>
              <Switch
                labelledBy={label}
                on={on}
                disabled={false}
                onToggle={() =>
                  press.mutate({
                    name: skill.name,
                    press: { do: "switch", heinzel: sessionId, on: !on },
                  })
                }
              />
            </li>
          );
        })}
      </ul>
      <Saving of={press} />
      {press.isError && <p role="alert">{reasonOf(press.error)}</p>}
      <NavRow onClick={() => navigate(SKILLS)} className="-ml-2 gap-1 self-start">
        {t("skills.of.all")}
        <ChevronRight aria-hidden className="size-4" />
      </NavRow>
    </div>
  );
}
