// All a skill says (ADR 0237): what it is for, its steps, what it asks for, and the files beside it. A stranger may have
// written it, so nothing of it is folded away before the yes, and the steps show as written, with no link to press.
import { useId } from "react";
import { lines, seen } from "@/heinzel/jobs/words";
import { t } from "@/i18n";
import type { Skill } from "./queries";
import { needsWords } from "./words";

const TEXT =
  "rounded-lg border border-border bg-background p-3 font-mono text-xs whitespace-pre-wrap [overflow-wrap:anywhere]";

function Part({ label, children }: { label: string; children: React.ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-1">
      <h3 id={id} className="text-xs font-medium text-muted-foreground">
        {label}
      </h3>
      {children}
    </section>
  );
}

export function SkillText({
  skill,
}: {
  skill: Pick<Skill, "description" | "text" | "texts" | "needs" | "left_out" | "head">;
}) {
  const head = Object.entries(skill.head);
  return (
    <div className="flex min-w-0 flex-col gap-4 text-sm">
      <Part label={t("skills.what")}>
        <p className="[overflow-wrap:anywhere]">{seen(skill.description)}</p>
      </Part>
      {skill.needs.length > 0 && <p>{t("skills.needs", { needs: needsWords(skill.needs) })}</p>}
      <Part label={t("skills.steps")}>
        <pre className={TEXT}>{lines(skill.text)}</pre>
      </Part>
      {Object.entries(skill.texts).map(([path, text]) => (
        <Part key={path} label={seen(path)}>
          <pre className={TEXT}>{lines(text)}</pre>
        </Part>
      ))}
      {skill.left_out.length > 0 && (
        <Part label={t("skills.leftOut")}>
          <ul>
            {skill.left_out.map((what) => (
              <li key={what} className="[overflow-wrap:anywhere]">
                {seen(what)}
              </li>
            ))}
          </ul>
        </Part>
      )}
      {head.length > 0 && (
        <Part label={t("skills.head")}>
          <ul>
            {head.map(([name, value]) => (
              <li key={name} className="[overflow-wrap:anywhere]">
                {seen(name)}: {seen(value)}
              </li>
            ))}
          </ul>
        </Part>
      )}
    </div>
  );
}
