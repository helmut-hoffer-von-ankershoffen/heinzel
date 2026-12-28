// One skill among those of a Heinzel (ADR 0237): its name with the one thing worth knowing, and a switch apart from it.
// A press opens it in place: what it is for, who wrote it and why, how it went here, and all that can be done with it.
import { ChevronDown, MessageCircle, MessageSquare, Pencil, Trash2, Undo2 } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { momentWords } from "@/heinzel/jobs/when";
import { seen } from "@/heinzel/jobs/words";
import { useOpenChatAt } from "@/heinzel/life";
import { keepFocus } from "@/heinzel/page/keepFocus";
import { t } from "@/i18n";
import { useCalendarZone } from "@/layout/agenda";
import { cn } from "@/lib/utils";
import type { Leave } from "./HeinzelSkills";
import { changedOf, fresh, type Group, madeOf, makerOf, type Told, userOf } from "./ofHeinzel";
import {
  canUndo,
  type Press,
  type Skill,
  type SkillRow,
  type SkillUser,
  type SkillVersion,
  undoOf,
  usePressSkill,
} from "./queries";
import { comesWords, dayWords, ideaWords, placeWords, writer } from "./words";

/** At most two facts under its name: whose it is where the heading doesn't say it, then what is most worth knowing. */
function factsOf(skill: SkillRow, group: Group, user: SkillUser | undefined, name: string, zone: string | undefined) {
  if (skill.comes_with) return comesWords(skill.comes_with);
  const maker = group === "others" ? makerOf(skill) : null;
  const from = skill.source
    ? t("skills.source", { source: seen(skill.source) })
    : maker && t("skills.maker", { name: seen(writer(maker)) });
  const changed = changedOf(skill);
  const last = changed ?? madeOf(skill);
  const how = () => {
    if (user?.off) return t("skills.row.off", { name });
    if (last && fresh(last.at)) {
      const when = dayWords(last.at, zone);
      return changed ? t("skills.row.changed", { who: seen(writer(last.by)), when }) : t("skills.row.new", { when });
    }
    if (!user?.times) return t("skills.row.unused");
    const once = user.times === 1;
    if (!user.last) return t(once ? "skills.times.one" : "skills.times.other", { count: user.times });
    const when = dayWords(user.last, zone);
    return t(once ? "skills.row.used.one" : "skills.row.used.other", { count: user.times, when });
  };
  return [from, how()].filter(Boolean).join(" · ");
}

/** Who wrote a version and when, its writer's own reason, and whose idea it was: only what hz noted. */
function Story({ told, changed, brought }: { told: Told; changed: boolean; brought: boolean }) {
  const zone = useCalendarZone();
  const { by, at, why } = told;
  const values = { name: seen(by.name), when: momentWords(at, zone) };
  const says = changed
    ? t(by.heinzel ? "skills.changed" : "skills.changedYou", values)
    : by.heinzel
      ? t("skills.wrote", values)
      : t(brought ? "skills.broughtYou" : "skills.wroteYou", values);
  const reason = why && t("skills.reason", { why: seen(why).replace(/[^.!?…]$/u, "$&.") });
  const rest = [reason, ideaWords(told)].filter(Boolean).join(" ");
  return (
    <div>
      <p>{says}</p>
      {rest && <p className="text-foreground/80">{rest}</p>}
    </div>
  );
}

/** The way to what it rests on; only where hz knows the place. */
function Said({ version, sessionId, leave }: { version: SkillVersion; sessionId: string; leave: Leave }) {
  const { session = "", cursor, by } = version;
  const openAt = useOpenChatAt(session);
  if (!session || !cursor) return null;
  const words =
    session === sessionId
      ? placeWords(version, "skills.said.here")
      : session === by.heinzel && by.name
        ? t("skills.said.other", { name: seen(by.name) })
        : placeWords(version, "skills.said.page");
  return (
    <Button type="button" variant="ghost" className="-ml-3 min-h-11" onClick={leave(() => openAt(cursor))}>
      <MessageSquare aria-hidden />
      {words}
    </Button>
  );
}

function usedHere({ times, well = 0, wrong = 0 }: SkillUser, name: string): string {
  const used = t(times === 1 ? "skills.open.used.one" : "skills.open.used.other", { name, count: times });
  // A chat has no verdict, so none is told of it.
  return well + wrong > 0 ? `${used} ${t("skills.open.went", { well, wrong })}` : used;
}

type Props = {
  skill: SkillRow;
  group: Group;
  sessionId: string;
  name: string;
  leave: Leave;
  /** It was put into the trash here. */
  gone: boolean;
  /** An undo here gave it this name again: its row is a new one, and the keyboard belongs there. */
  arrives: boolean;
  /** What hz answered to a press after which the row may stand elsewhere, or not at all. */
  onMoved: (now: Skill) => void;
  onRead: () => void;
  onChange: () => void;
};

/** The presses after which its row may stand elsewhere, or lose the pressed button. */
type Move = Extract<Press, { do: "retire" | "bring-back" | "undo" }>;

/** Why hz refused the last press, where that press is. */
const Refused = ({ press }: { press: ReturnType<typeof usePressSkill> }) =>
  press.isError && <p role="alert">{reasonOf(press.error)}</p>;

function Opened({
  skill,
  sessionId,
  name,
  leave,
  gone,
  onRead,
  onChange,
  press,
  onMove,
}: Omit<Props, "group" | "arrives" | "onMoved"> & {
  press: ReturnType<typeof usePressSkill>;
  onMove: (press: Move) => void;
}) {
  const user = userOf(skill, sessionId);
  const [made, changed] = [madeOf(skill), changedOf(skill)];
  const said = [skill.now, skill.made].find((version) => version?.cursor);
  const busy = press.isPending;
  // The answer to a press is there before the list is read again.
  const newest = press.data && press.data.version >= skill.version ? press.data : skill;
  if (skill.comes_with) return <p>{seen(skill.description)}</p>;
  return (
    <>
      <p>{seen(skill.description)}</p>
      {made && <Story told={made} changed={false} brought={made.what === "brought-in" || skill.source !== ""} />}
      {changed && <Story told={changed} changed brought={false} />}
      {said && <Said version={said} sessionId={sessionId} leave={leave} />}
      {user && user.times > 0 && <p>{usedHere(user, name)}</p>}
      {gone ? (
        <div className="flex flex-wrap items-center gap-3">
          <p role="status">{t("skills.open.gone")}</p>
          <Button type="button" className="min-h-11" disabled={busy} onClick={() => onMove({ do: "bring-back" })}>
            <Undo2 aria-hidden />
            {t("skills.bringBack")}
          </Button>
        </div>
      ) : (
        <div className="flex flex-col items-start gap-2">
          <div className="flex flex-wrap gap-2">
            <Button type="button" className="min-h-11" onClick={onRead}>
              <Pencil aria-hidden />
              {t("skills.open.read")}
            </Button>
            <Button type="button" className="min-h-11" onClick={onChange}>
              <MessageCircle aria-hidden />
              {t("skills.open.change")}
            </Button>
            {canUndo(newest) && (
              <Button type="button" className="min-h-11" disabled={busy} onClick={() => onMove(undoOf(skill))}>
                <Undo2 aria-hidden />
                {t("skills.undo")}
              </Button>
            )}
            <Button type="button" className="min-h-11" disabled={busy} onClick={() => onMove({ do: "retire" })}>
              <Trash2 aria-hidden />
              {t("skills.retire")}
            </Button>
          </div>
          <p className="text-xs text-muted-foreground @lg:text-sm">{t("skills.open.retireHelp")}</p>
        </div>
      )}
      {press.variables?.press.do !== "switch" && <Refused press={press} />}
    </>
  );
}

export function OneSkill({ group, arrives, onMoved, ...props }: Props) {
  const { skill, sessionId, name, gone } = props;
  const id = useId();
  const zone = useCalendarZone();
  const press = usePressSkill();
  const title = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const user = userOf(skill, sessionId);
  const off = user?.off ?? false;
  const switched = press.isError && press.variables.press.do === "switch";
  useEffect(() => {
    if (arrives) keepFocus(title.current);
  }, [arrives]);
  /** The pressed button goes away with it: the keyboard stays in this row. */
  const move = (what: Move) =>
    press.mutate(
      { name: skill.name, press: what },
      {
        onSuccess: (now) => {
          onMoved(now);
          keepFocus(title.current);
        },
      },
    );
  return (
    <li>
      <div className="flex items-center">
        <Button
          ref={title}
          type="button"
          variant="ghost"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen(!open)}
          className="h-auto min-h-12 min-w-0 flex-1 justify-start gap-3 rounded-none px-3 py-2 text-left font-normal whitespace-normal @lg:text-base"
        >
          <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
            <span id={`${id}-title`} className={cn("block font-medium", (off || gone) && "text-muted-foreground")}>
              {seen(skill.title)}
            </span>
            {!open && (
              <span className="hidden truncate text-sm text-muted-foreground @lg:block">{seen(skill.description)}</span>
            )}
            <span className="block text-xs text-muted-foreground @lg:text-sm">
              {gone && !open ? t("skills.open.gone") : factsOf(skill, group, user, name, zone)}
            </span>
          </span>
          <ChevronDown aria-hidden className={cn("size-4 text-muted-foreground", open && "rotate-180")} />
        </Button>
        {!skill.comes_with && !gone && (
          <div className="flex min-h-11 shrink-0 items-center pr-3 pl-1">
            <Switch
              labelledBy={`${id}-title`}
              on={!off}
              disabled={press.isPending}
              onToggle={() => press.mutate({ name: skill.name, press: { do: "switch", heinzel: sessionId, on: off } })}
            />
          </div>
        )}
      </div>
      {switched && (
        <div className="px-3 pb-3">
          <Refused press={press} />
        </div>
      )}
      <div id={id} hidden={!open} className="flex flex-col items-start gap-3 px-3 pt-1 pb-4 [overflow-wrap:anywhere]">
        {open && <Opened {...props} press={press} onMove={move} />}
      </div>
    </li>
  );
}
