// What the skill of a job asks for (ADR 0237), wherever a person says yes to the job or changes it: the job has only the
// rights it was given, and its skill brings none along.
import { t } from "@/i18n";
import { useSkills } from "./queries";
import { needsWords } from "./words";

function Needs({ skill }: { skill: string }) {
  const needs = useSkills().data?.skills.find((one) => one.name === skill)?.needs ?? [];
  if (needs.length === 0) return null;
  return <p className="text-xs text-muted-foreground">{t("skills.needs", { needs: needsWords(needs) })}</p>;
}

/** Nothing is asked of hz for a job without a skill. */
export const SkillNeeds = ({ skill }: { skill: string | null | undefined }) => (skill ? <Needs skill={skill} /> : null);
