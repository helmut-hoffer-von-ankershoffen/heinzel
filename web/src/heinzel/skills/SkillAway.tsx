// Beside a job whose skill is in the trash or switched off for its Heinzel (ADR 0237): its runs can't begin then, and here
// is the press that brings it back. The job itself stays as it is, and everything else about it can be changed.
import { Undo2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { seen } from "@/heinzel/jobs/words";
import { reasonOf } from "@/heinzel/press";
import { Saving } from "@/heinzel/Saving";
import { t } from "@/i18n";
import { usePressSkill, useSkills } from "./queries";

/** The skill of this job is in the trash, or switched off for this Heinzel: none of its runs gets anywhere so. */
export function SkillAway({
  sessionId,
  name,
  skill,
  title,
  off,
}: {
  sessionId: string;
  name: string;
  skill: string;
  title: string | undefined;
  off: boolean;
}) {
  const away = useSkills(true);
  const press = usePressSkill();
  const its = away.data?.skills.find((one) => one.name === skill);
  if (!off && away.isPending) return null;
  const said = off ? "off" : its?.state === "retired" ? "retired" : its?.state === "waits" ? "waits" : "gone";
  return (
    <div className="flex min-w-0 flex-col items-start gap-2 text-sm">
      <p className="text-warn [overflow-wrap:anywhere]">
        {t(`jobs.skill.${said}`, { name, skill: seen(title ?? its?.title ?? skill) })}
      </p>
      {(off || said === "retired") && (
        <Button
          type="button"
          className="min-h-11"
          disabled={press.isPending}
          onClick={() =>
            press.mutate({
              name: skill,
              press: off ? { do: "switch", heinzel: sessionId, on: true } : { do: "bring-back" },
            })
          }
        >
          <Undo2 aria-hidden />
          {t(off ? "jobs.skill.switchOn" : "skills.bringBack")}
        </Button>
      )}
      <Saving of={press} />
      {press.isError && <p role="alert">{reasonOf(press.error)}</p>}
    </div>
  );
}
