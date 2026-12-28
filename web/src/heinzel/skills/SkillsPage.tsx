// All skills of your Heinzels (`/heinzel/skills`, ADR 0237): what each is for, who used it last and how it went. What
// waits for a yes comes first. A press opens one; the trash is a second list.
import { ChevronRight, FolderInput, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { Loaded, Page } from "@/components/common";
import { Button } from "@/components/ui/button";
import { NavRow } from "@/components/ui/nav-row";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { momentWords } from "@/heinzel/jobs/when";
import { seen } from "@/heinzel/jobs/words";
import { t } from "@/i18n";
import { useCalendarZone } from "@/layout/agenda";
import { BringIn } from "./BringIn";
import { makerOf } from "./ofHeinzel";
import { type SkillRow, useDecideLeaving, useSkills } from "./queries";
import { SkillEditor } from "./SkillEditor";
import { comesWords, skillPath, usedWords, writer } from "./words";

/** Whose it is, as far as hz says it. */
function whose(skill: SkillRow): string | null {
  if (skill.source) return t("skills.source", { source: seen(skill.source) });
  const maker = makerOf(skill);
  return maker && t("skills.maker", { name: seen(writer(maker)) });
}

/** The line under what it is for: what it waits for, or whose it is and its last use. */
function second(skill: SkillRow, zone: string | undefined): string {
  if (skill.comes_with) return comesWords(skill.comes_with);
  if (skill.state === "waits") return t("skills.waits");
  const how = () => {
    if (skill.goes) return t("skills.goes", { when: momentWords(skill.goes, zone) });
    if (!skill.last) return t("skills.never");
    const last = t("skills.last", { name: seen(skill.last.name), when: momentWords(skill.last.at, zone) });
    return `${last} · ${usedWords(skill)}`;
  };
  return [whose(skill), how()].filter(Boolean).join(" · ");
}

export function SkillLine({ skill, zone }: { skill: SkillRow; zone: string | undefined }) {
  const navigate = useNavigate();
  const words = (
    <span className="flex min-w-0 flex-1 flex-col gap-0.5 [overflow-wrap:anywhere]">
      <span className="font-medium">{skill.title}</span>
      <span className="line-clamp-2 text-muted-foreground">{seen(skill.description)}</span>
      <span className={skill.state === "waits" ? "text-xs font-medium" : "text-xs text-muted-foreground"}>
        {second(skill, zone)}
      </span>
    </span>
  );
  if (skill.comes_with) return <div className="flex min-h-11 items-center gap-3 p-3 text-sm">{words}</div>;
  return (
    <NavRow onClick={() => navigate(skillPath(skill.name))} className="w-full p-3">
      {words}
      <ChevronRight aria-hidden className="size-4 shrink-0 text-muted-foreground" />
    </NavRow>
  );
}

/** Several were deleted on another Mac at once: a press says whether they go here too. */
function Leaving({ skills }: { skills: SkillRow[] }) {
  const decide = useDecideLeaving();
  const macs = [...new Set(skills.map((one) => one.leaving))];
  return macs.map((mac) => {
    const those = skills.filter((one) => one.leaving === mac);
    const names = those.map((one) => one.name);
    const words = names.length === 1 ? "skills.leavingOne" : "skills.leaving";
    return (
      <section key={mac} className="flex flex-col gap-3 rounded-lg border border-border bg-card p-4 text-sm">
        <p className="font-medium [overflow-wrap:anywhere]">{t(words, { mac: seen(mac) })}</p>
        <p className="[overflow-wrap:anywhere]">{those.map((one) => one.title).join(", ")}</p>
        <div className="flex flex-wrap gap-2">
          <Button type="button" disabled={decide.isPending} onClick={() => decide.mutate({ names, keep: true })}>
            {t(`${words}.keep`)}
          </Button>
          <Button type="button" disabled={decide.isPending} onClick={() => decide.mutate({ names, keep: false })}>
            <Trash2 aria-hidden />
            {t(`${words}.go`)}
          </Button>
        </div>
        {decide.isError && <p role="alert">{reasonOf(decide.error)}</p>}
      </section>
    );
  });
}

export function SkillsPage() {
  const navigate = useNavigate();
  const zone = useCalendarZone();
  const [away, setAway] = useState(false);
  const [open, setOpen] = useState<"new" | "bring" | null>(null);
  const list = useSkills(away);
  const show = (name: string) => navigate(skillPath(name));
  return (
    <Page title={t("skills.title")} intro={t("skills.intro")}>
      {open === "new" ? (
        <SkillEditor skill={null} onSaved={show} onCancel={() => setOpen(null)} />
      ) : open === "bring" ? (
        <BringIn onCame={show} onCancel={() => setOpen(null)} />
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button type="button" onClick={() => setOpen("new")}>
            <Plus aria-hidden />
            {t("skills.new")}
          </Button>
          <Button type="button" onClick={() => setOpen("bring")}>
            <FolderInput aria-hidden />
            {t("skills.bringIn")}
          </Button>
          <Button type="button" variant="ghost" onClick={() => setAway(!away)}>
            {!away && <Trash2 aria-hidden />}
            {t(away ? "skills.back" : "skills.away")}
          </Button>
        </div>
      )}
      <Loaded query={list}>
        {({ skills, problems, learns }) => (
          <>
            <Leaving skills={skills.filter((one) => one.leaving)} />
            {skills.length === 0 ? (
              <div className="flex flex-col gap-1 text-sm">
                <p>{t(away ? "skills.awayNone" : "skills.none")}</p>
                {!away && (
                  <p className="text-muted-foreground">
                    {[t("skills.noneHelp"), learns === "on" && t("skills.noneLearns")].filter(Boolean).join(" ")}
                  </p>
                )}
              </div>
            ) : (
              <ul className="divide-y divide-border rounded-lg border border-border bg-card">
                {skills.map((skill) => (
                  <li key={`${skill.comes_with}/${skill.name}`}>
                    <SkillLine skill={skill} zone={zone} />
                  </li>
                ))}
              </ul>
            )}
            {problems.map((what) => (
              <p key={what} className="text-sm text-muted-foreground [overflow-wrap:anywhere]">
                {t("skills.problem", { what: seen(what) })}
              </p>
            ))}
            {!away && <p className="text-sm text-muted-foreground">{t("skills.otherApps")}</p>}
          </>
        )}
      </Loaded>
    </Page>
  );
}
