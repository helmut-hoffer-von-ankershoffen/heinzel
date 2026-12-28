// The skills of one Heinzel, behind their line in "Inside NAME" (ADR 0237): what waits for a yes, then all it can go by,
// in groups by who made them. Whatever leads elsewhere goes through `leave`; words for the chat are put into its field
// and never sent.
import { ChevronRight, MessageCircle, Settings2 } from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import { useNavigate } from "react-router";
import { prefillDurableDraft } from "@/chat/durableDraft";
import { useSettingsTarget } from "@/components/SettingsShortcut";
import { Button } from "@/components/ui/button";
import { NavRow } from "@/components/ui/nav-row";
import type { HeinzelAsk } from "@/heinzel/jobs/types";
import { seen } from "@/heinzel/jobs/words";
import { t } from "@/i18n";
import { useOpenChat } from "@/lib/chatIntent";
import { OneSkill } from "./OneSkill";
import { byChange, GROUPS, groupOf, type Waiting, waitingOf } from "./ofHeinzel";
import type { HeinzelSkills as Known, Skill, SkillRow } from "./queries";
import { SKILLS, skillPath } from "./words";

/** Wraps a press that leads elsewhere: what covers the chat makes room first. */
export type Leave = (go: () => void) => () => void;

function Group({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-2">
      <h4 id={id} className="font-medium">
        {title}
      </h4>
      <ul className="flex flex-col divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
        {children}
      </ul>
    </section>
  );
}

/** Nothing is told of it twice: its card in the chat, or its page, says all and has the answer. */
function Waits({ waiting, onGo }: { waiting: Waiting; onGo: () => void }) {
  const id = useId();
  const folder = waiting.did === "folder";
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2">
      <span id={id} className="min-w-0 flex-1 basis-40 [overflow-wrap:anywhere]">
        {t(`skills.waiting.${waiting.did}`, { skill: seen(waiting.title) })}
      </span>
      <Button type="button" className="min-h-11" aria-describedby={id} onClick={onGo}>
        {t(folder ? "skills.waiting.read" : "skills.waiting.answer")}
      </Button>
    </li>
  );
}

/** What was put into the trash here: its row stays until the line closes, with the way back. One brought back stays
 * only until hz's list is read again: then the list says what there is. */
type Kept = Record<string, { skill: SkillRow; gone: boolean }>;

export function HeinzelSkills({
  sessionId,
  name,
  known: { skills, learns = "on" },
  readAt,
  asks,
  leave,
}: {
  sessionId: string;
  name: string;
  known: Known;
  /** When hz's list was read; 0 while it is the one from before a new message. */
  readAt: number;
  asks: readonly HeinzelAsk[];
  leave: Leave;
}) {
  const navigate = useNavigate();
  const openChat = useOpenChat();
  const settings = useSettingsTarget("heinzels");
  const [kept, setKept] = useState<Kept>({});
  const [renamed, setRenamed] = useState("");
  const [lastRead, setLastRead] = useState(readAt);
  const on = skills.filter(({ state }) => state === "on");
  const names = new Set(on.filter((skill) => !skill.comes_with).map((skill) => skill.name));
  if (readAt && readAt !== lastRead) {
    setLastRead(readAt);
    setKept(Object.fromEntries(Object.entries(kept).filter(([one, { gone }]) => gone && !names.has(one))));
  }
  /** An undo can end in the trash too, for before the first version there is none, or give an older name back. */
  const moved = (skill: SkillRow, now: Skill) => {
    setKept((all) => ({ ...all, [skill.name]: { skill, gone: now.state === "retired" } }));
    setRenamed(now.name === skill.name ? "" : now.name);
  };
  const go = (path: string) => leave(() => void navigate(path));
  /** Into the message field; what was typed there already stays. */
  const write = (words: string) => () => {
    if (prefillDurableDraft(sessionId, words)) leave(() => openChat(sessionId))();
  };
  const waiting = waitingOf(skills, asks);
  const away = Object.values(kept).flatMap(({ skill }) => (names.has(skill.name) ? [] : [skill]));
  const shown = [...on, ...away].sort(byChange);
  return (
    <div className="flex flex-col gap-5 text-sm @lg:text-base">
      {waiting.length > 0 && (
        <Group title={t("skills.group.waits")}>
          {waiting.map((one) => (
            <Waits
              key={one.name}
              waiting={one}
              onGo={one.did === "folder" ? go(skillPath(one.name)) : leave(() => openChat(sessionId))}
            />
          ))}
        </Group>
      )}
      {GROUPS.map((group) => {
        const those = shown.filter((skill) => groupOf(skill, sessionId) === group);
        if (those.length === 0) return null;
        return (
          <Group key={group} title={t(`skills.group.${group}`, { name })}>
            {those.map((skill) => (
              <OneSkill
                key={`${skill.comes_with}/${skill.name}`}
                {...{ skill, group, sessionId, name, leave }}
                gone={!skill.comes_with && kept[skill.name]?.gone === true}
                arrives={!skill.comes_with && skill.name === renamed}
                onMoved={(now) => moved(skill, now)}
                onRead={go(skillPath(skill.name))}
                onChange={write(t("skills.open.changeText", { skill: skill.title }))}
              />
            ))}
          </Group>
        );
      })}
      <div className="flex flex-col items-start gap-3">
        {on.length === 0 && <p>{t("skills.first", { name })}</p>}
        {(on.length === 0 || learns !== "on") && <p>{t(`skills.learns.${learns}`, { name })}</p>}
        {learns === "told" && (
          <Button type="button" className="min-h-11" onClick={write(t("skills.learns.againText"))}>
            <MessageCircle aria-hidden />
            {t("skills.learns.again")}
          </Button>
        )}
        {learns === "off" && (
          <Button type="button" className="min-h-11" onClick={go(settings)}>
            <Settings2 aria-hidden />
            {t("skills.learns.settings")}
          </Button>
        )}
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <Button type="button" className="min-h-11" onClick={write(t("skills.makeText"))}>
            <MessageCircle aria-hidden />
            {t("skills.make")}
          </Button>
          <NavRow onClick={go(SKILLS)} className="gap-1 text-muted-foreground">
            {t("skills.of.all")}
            <ChevronRight aria-hidden className="size-4" />
          </NavRow>
        </div>
      </div>
    </div>
  );
}
