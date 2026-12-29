// A skill as a person writes it: a name, what it is for, and its steps (ADR 0237). It is saved with one press, over the
// text that was on the screen; one that changed meanwhile is refused, and nothing typed is lost.
import { useEffect, useId, useState } from "react";
import { StableInput, StableTextarea } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { registerReloadHold } from "@/features/runtime/updates/work";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { t } from "@/i18n";
import { type Skill, useSaveSkill } from "./queries";

/** As long as `name`, `description` and SKILL.md may be (`_skill_declarations.py`). */
const MAX_NAME = 64;
const MAX_ABOUT = 1024;
const MAX_STEPS = 60_000;
const FIELD = "min-h-11 rounded-lg border border-border bg-input px-3 py-2 text-sm";
const LABEL = "text-xs font-medium text-muted-foreground";

export function SkillEditor({
  skill,
  onSaved,
  onCancel,
}: {
  /** The one to change; null for a new one. */
  skill: Skill | null;
  onSaved: (name: string) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const save = useSaveSkill();
  const [name, setName] = useState(skill?.title ?? "");
  const [about, setAbout] = useState(skill?.description ?? "");
  const [steps, setSteps] = useState(skill?.text ?? "");
  // The text the person began with: a change by somebody else must not slip under what they write.
  const [saw] = useState(skill?.print ?? "");
  const differs =
    name !== (skill?.title ?? "") || about !== (skill?.description ?? "") || steps !== (skill?.text ?? "");
  // Words nobody has saved yet hold off the reload an automatic update needs.
  useEffect(() => registerReloadHold(() => differs && "words"), [differs]);
  const ready = differs && name.trim() !== "" && about.trim() !== "" && steps.trim() !== "";
  const send = () =>
    save.mutate(
      skill
        ? {
            name: skill.name,
            description: about,
            text: steps,
            new_name: name === skill.title ? "" : name,
            saw,
            new: false,
          }
        : { name, description: about, text: steps, new_name: "", saw: "", new: true },
      { onSuccess: (now) => onSaved(now.name) },
    );
  return (
    <form
      className="flex max-w-2xl flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (ready && !save.isPending) send();
      }}
    >
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}n`} className={LABEL}>
          {t("skills.name")}
        </label>
        <StableInput
          id={`${id}n`}
          value={name}
          maxLength={MAX_NAME}
          placeholder={t("skills.nameHint")}
          onValue={setName}
          className={FIELD}
        />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}a`} className={LABEL}>
          {t("skills.what")}
        </label>
        <StableTextarea
          id={`${id}a`}
          value={about}
          maxLength={MAX_ABOUT}
          rows={2}
          grows
          placeholder={t("skills.whatHint")}
          onValue={setAbout}
          className={`${FIELD} resize-none`}
        />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}s`} className={LABEL}>
          {t("skills.steps")}
        </label>
        <StableTextarea
          id={`${id}s`}
          value={steps}
          maxLength={MAX_STEPS}
          rows={8}
          grows
          placeholder={t("skills.stepsHint")}
          onValue={setSteps}
          className={`${FIELD} resize-none`}
        />
      </div>
      {save.isError && <p role="alert">{reasonOf(save.error)}</p>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="solid" disabled={!ready || save.isPending}>
          {t("skills.save")}
        </Button>
        <Button type="button" onClick={onCancel}>
          {t("skills.cancel")}
        </Button>
      </div>
    </form>
  );
}
