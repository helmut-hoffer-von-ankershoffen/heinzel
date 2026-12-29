// One skill (`/heinzel/skill/:name`, ADR 0237): what it says, who can use it, when it was used and how that went, and
// every version with a way back. A Heinzel's answer links here with what it has just written.
import { ArrowLeft, MessageCircle, Pencil, RotateCcw, Trash2, Undo2 } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { useHeinzelSessions } from "@/api/queries";
import { defaultHeinzel, rememberedHeinzel } from "@/chat/defaultHeinzel";
import { prefillDurableDraft } from "@/chat/durableDraft";
import { Loaded } from "@/components/common";
import { StableSelect } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { momentWords, together } from "@/heinzel/jobs/when";
import { seen } from "@/heinzel/jobs/words";
import { useOpenChatAt } from "@/heinzel/life";
import { ConfirmDialog } from "@/heinzel/page/ConfirmDialog";
import { reasonOf } from "@/heinzel/press";
import { Saving } from "@/heinzel/Saving";
import { t } from "@/i18n";
import { useCalendarZone } from "@/layout/agenda";
import { useOpenChat } from "@/lib/chatIntent";
import { focusInPane } from "@/lib/paneFocus";
import { canUndo, type Skill, type SkillVersion, undoOf, useDropSkill, usePressSkill, useSkill } from "./queries";
import { SkillEditor } from "./SkillEditor";
import { SkillText } from "./SkillText";
import { didWords, ideaWords, placeWords, SKILLS, skillPath, usedWords, writer } from "./words";

function useLiving() {
  const list = useHeinzelSessions();
  return (list.data?.sessions ?? []).filter((one) => one.state !== "retired");
}

/** A Heinzel to try it with, and its chat with the words in the box: the person reads and sends them. */
function TryOnce({ skill }: { skill: Skill }) {
  const living = useLiving();
  const openChat = useOpenChat();
  const id = useId();
  const [chosen, setChosen] = useState("");
  const to = chosen || defaultHeinzel(living, rememberedHeinzel()) || "";
  if (!to) return null;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button
        type="button"
        onClick={() => {
          if (prefillDurableDraft(to, t("skills.tryText", { name: skill.title }))) openChat(to);
        }}
      >
        <MessageCircle aria-hidden />
        {t("skills.try")}
      </Button>
      {living.length > 1 && (
        <>
          <label htmlFor={id} className="sr-only">
            {t("skills.tryWith")}
          </label>
          <StableSelect
            id={id}
            value={to}
            onValue={setChosen}
            className="h-9 rounded-lg border border-border bg-input px-2 text-sm"
          >
            {living.map((one) => (
              <option key={one.session_id} value={one.session_id}>
                {seen(one.name)}
              </option>
            ))}
          </StableSelect>
        </>
      )}
    </div>
  );
}

/** Every Heinzel with a switch, and what it did with this skill. */
function Who({ skill, zone }: { skill: Skill; zone: string | undefined }) {
  const living = useLiving();
  const press = usePressSkill();
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-2 text-sm">
      <h2 id={id} className="font-semibold">
        {t("skills.who")}
      </h2>
      {living.length === 0 && <p className="text-muted-foreground">{t("skills.whoNone")}</p>}
      <ul className="divide-y divide-border">
        {living.map(({ session_id: heinzel, name }) => {
          const user = skill.users.find((one) => one.heinzel === heinzel);
          const label = `${id}${heinzel}`;
          const facts = [
            user?.jobs.length ? t("skills.jobs", { jobs: together(user.jobs.map(seen)) }) : null,
            user?.last ? momentWords(user.last, zone) : null,
            user?.times ? t(user.times === 1 ? "skills.times.one" : "skills.times.other", { count: user.times }) : null,
          ].filter(Boolean);
          return (
            <li key={heinzel} className="flex min-h-11 items-center gap-3 py-2">
              <span className="flex min-w-0 flex-1 flex-col [overflow-wrap:anywhere]">
                <span>{seen(name)}</span>
                {facts.length > 0 && <span className="text-xs text-muted-foreground">{facts.join(" · ")}</span>}
              </span>
              <span id={label} className="sr-only">
                {t("skills.canUse", { name })}
              </span>
              <Switch
                labelledBy={label}
                on={!user?.off}
                disabled={false}
                onToggle={() =>
                  press.mutate({ name: skill.name, press: { do: "switch", heinzel, on: user?.off ?? false } })
                }
              />
            </li>
          );
        })}
      </ul>
      <Saving of={press} />
      {press.isError && <p role="alert">{reasonOf(press.error)}</p>}
    </section>
  );
}

function Uses({ skill, zone }: { skill: Skill; zone: string | undefined }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-2 text-sm">
      <h2 id={id} className="font-semibold">
        {t("skills.uses")}
      </h2>
      <p className="text-muted-foreground">{usedWords(skill)}</p>
      <ul className="flex flex-col gap-1">
        {skill.uses.map((use) => (
          <li key={`${use.at}${use.turn}`} className="[overflow-wrap:anywhere]">
            {[seen(use.name), momentWords(use.at, zone), t(`skills.went.${use.went}`)].join(" · ")}
            {use.why && <span className="block text-xs text-muted-foreground">{seen(use.why)}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The way to the words a version rests on, in the chat where they were said. */
function Said({ version }: { version: SkillVersion }) {
  const { session = "", cursor, number } = version;
  const openAt = useOpenChatAt(session);
  if (!session || !cursor) return null;
  const words = placeWords(version, "skills.said.page");
  return (
    <Button
      type="button"
      size="sm"
      aria-label={`${words}: ${t("skills.version", { version: number })}`}
      onClick={() => openAt(cursor)}
    >
      {words}
    </Button>
  );
}

function Versions({
  skill,
  zone,
  shown,
  onShow,
}: {
  skill: Skill;
  zone: string | undefined;
  shown: number;
  onShow: (number: number | null) => void;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-2 text-sm">
      <h2 id={id} className="font-semibold">
        {t("skills.versions")}
      </h2>
      <ul className="flex flex-col gap-2">
        {skill.versions.map((each) => (
          <li key={each.number} className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="min-w-0 flex-1 basis-60 [overflow-wrap:anywhere]">
              {[
                t("skills.version", { version: each.number }),
                didWords(each.what),
                seen(writer(each.by)),
                momentWords(each.at, zone),
              ].join(" · ")}
              {each.why && <span className="block text-xs text-muted-foreground">{seen(each.why)}</span>}
              {ideaWords(each) && <span className="block text-xs text-muted-foreground">{ideaWords(each)}</span>}
            </span>
            <Said version={each} />
            {each.number === skill.version ? (
              <span className="text-xs text-muted-foreground">{t("skills.now")}</span>
            ) : (
              each.number !== shown && (
                <Button
                  type="button"
                  size="sm"
                  aria-label={`${t("skills.see")}: ${t("skills.version", { version: each.number })}`}
                  onClick={() => onShow(each.number)}
                >
                  {t("skills.see")}
                </Button>
              )
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

function One({
  skill,
  number,
  onShow,
}: {
  skill: Skill;
  number: number | null;
  onShow: (number: number | null) => void;
}) {
  const navigate = useNavigate();
  const zone = useCalendarZone();
  const press = usePressSkill();
  const drop = useDropSkill();
  const heading = useRef<HTMLHeadingElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const [editing, setEditing] = useState(false);
  const [dropping, setDropping] = useState(false);
  // biome-ignore lint/correctness/useExhaustiveDependencies: another skill's address moves the focus to its name
  useEffect(() => {
    if (!focusInPane()) heading.current?.focus();
  }, [skill.name]);
  const act = (what: Parameters<typeof press.mutate>[0]["press"]) =>
    press.mutate(
      { name: skill.name, press: what },
      {
        onSuccess: (now) => {
          onShow(null);
          // Undo may take back a new name too.
          if (now.name !== skill.name) navigate(skillPath(now.name), { replace: true });
        },
      },
    );
  const gone = skill.state === "retired";
  const { made } = skill;
  const older = number !== null && number !== skill.version;
  const written = { version: skill.version, when: skill.at ? momentWords(skill.at, zone) : "" };
  if (editing)
    return (
      <SkillEditor
        skill={skill}
        onSaved={(name) => {
          setEditing(false);
          if (name !== skill.name) navigate(skillPath(name), { replace: true });
        }}
        onCancel={() => setEditing(false)}
      />
    );
  return (
    <>
      <header className="flex flex-col gap-1">
        <h1 ref={heading} tabIndex={-1} className="text-xl font-semibold outline-none [overflow-wrap:anywhere]">
          {skill.title}
        </h1>
        {made && made.number !== skill.version && made.what === "made" && (
          <p className="text-sm text-muted-foreground [overflow-wrap:anywhere]">
            {t(made.by.heinzel ? "skills.wrote" : "skills.wroteYou", {
              name: seen(made.by.name),
              when: momentWords(made.at, zone),
            })}
          </p>
        )}
        <p className="text-sm text-muted-foreground [overflow-wrap:anywhere]">
          {skill.by.heinzel ? t("skills.by", { ...written, name: seen(skill.by.name) }) : t("skills.byYou", written)}
        </p>
        {skill.workspace && (
          <p className="text-sm text-muted-foreground [overflow-wrap:anywhere]">
            {t("skills.came", { mac: seen(skill.workspace) })}
          </p>
        )}
        {skill.source && (
          <p className="text-sm text-muted-foreground [overflow-wrap:anywhere]">
            {t("skills.source", { source: seen(skill.source) })}
          </p>
        )}
        {skill.after_reading && <p className="text-sm text-muted-foreground">{t("skills.afterReading")}</p>}
      </header>
      {skill.state === "waits" && (
        <div className="flex flex-col items-start gap-3 rounded-lg border border-border bg-card p-4 text-sm">
          <p>{skill.workspace ? t("skills.cameHelp", { mac: seen(skill.workspace) }) : t("skills.waitsHelp")}</p>
          <Button
            type="button"
            variant="solid"
            disabled={press.isPending}
            onClick={() => act({ do: "allow", saw: skill.print })}
          >
            {t("skills.allow")}
          </Button>
        </div>
      )}
      {older ? (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <p className="min-w-0 flex-1 basis-60">{t("skills.older", { version: number })}</p>
          {!gone && (
            <Button type="button" disabled={press.isPending} onClick={() => act({ do: "back-to", number })}>
              <RotateCcw aria-hidden />
              {t("skills.takeBack")}
            </Button>
          )}
          <Button type="button" onClick={() => onShow(null)}>
            {t("skills.toNow")}
          </Button>
        </div>
      ) : gone ? (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          {skill.goes && (
            <p className="min-w-0 flex-1 basis-60">{t("skills.goes", { when: momentWords(skill.goes, zone) })}</p>
          )}
          <Button type="button" disabled={press.isPending} onClick={() => act({ do: "bring-back" })}>
            <Undo2 aria-hidden />
            {t("skills.bringBack")}
          </Button>
          <Button ref={opener} type="button" onClick={() => setDropping(true)}>
            <Trash2 aria-hidden />
            {t("skills.drop")}
          </Button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          {skill.state === "on" && <TryOnce skill={skill} />}
          <Button type="button" onClick={() => setEditing(true)}>
            <Pencil aria-hidden />
            {t("skills.edit")}
          </Button>
          {canUndo(skill) && (
            <Button type="button" disabled={press.isPending} onClick={() => act(undoOf(skill))}>
              <Undo2 aria-hidden />
              {t("skills.undo")}
            </Button>
          )}
          <Button type="button" disabled={press.isPending} onClick={() => act({ do: "retire" })}>
            <Trash2 aria-hidden />
            {t("skills.retire")}
          </Button>
        </div>
      )}
      {press.isError && <p role="alert">{reasonOf(press.error)}</p>}
      <SkillText skill={skill} />
      {skill.state === "on" && <Who skill={skill} zone={zone} />}
      <Uses skill={skill} zone={zone} />
      <Versions skill={skill} zone={zone} shown={number ?? skill.version} onShow={onShow} />
      {dropping && (
        <ConfirmDialog
          title={t("skills.dropAsk", { name: skill.title })}
          confirm={t("skills.drop")}
          cancel={t("skills.keep")}
          opener={opener}
          busy={drop.isPending}
          destructive
          onConfirm={() => drop.mutate(skill.name, { onSuccess: () => navigate(SKILLS) })}
          onCancel={() => setDropping(false)}
        >
          <p>{t("skills.dropHelp")}</p>
          {drop.isError && <p role="alert">{reasonOf(drop.error)}</p>}
        </ConfirmDialog>
      )}
    </>
  );
}

export function SkillPage() {
  const { name = "" } = useParams();
  const navigate = useNavigate();
  const [number, setNumber] = useState<number | null>(null);
  const skill = useSkill(name, number);
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 p-4 sm:p-6">
      <Button
        type="button"
        variant="ghost"
        data-pane-action
        onClick={() => navigate(SKILLS)}
        className="-ml-3 self-start text-muted-foreground"
      >
        <ArrowLeft aria-hidden />
        {t("skills.back")}
      </Button>
      <Loaded query={skill}>{(one) => <One key={one.name} skill={one} number={number} onShow={setNumber} />}</Loaded>
    </div>
  );
}
