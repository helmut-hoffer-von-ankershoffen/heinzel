// Settings, Workspaces (ADR 0219): connect two workspaces of one person, see how they stand, cut one off. A code is
// made here and put into the other one; each side shows the other's name and address, and each needs its own press.
import { Check, Copy, Files, Hand, Link2, Trash2, Unlink, X } from "lucide-react";
import { type ReactNode, useId, useRef, useState } from "react";
import { useHeinzelSessions } from "@/api/queries";
import { Loaded } from "@/components/common";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented";
import { Switch } from "@/components/ui/switch";
import { format, t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { HowItIs } from "./HowItIs";
import {
  type Shares,
  type Together,
  useAccept,
  useAllow,
  useCut,
  useHandOver,
  useInvite,
  useJoin,
  useLetChats,
  useLookAtCode,
  useRename,
  useShowChats,
  useWorkspaces,
  type Workspace,
  type Workspaces,
} from "./workspaces";

const FIELD = "h-9 min-w-0 flex-1 rounded-lg border border-border bg-input px-2 text-sm";
const CARD = "space-y-2 rounded-md border border-border p-3";
const words = (shares: Shares) => t(shares === "everything" ? "workspaces.everything" : "workspaces.handedOver");

export function WorkspacesSettings() {
  const state = useWorkspaces();
  return (
    <section aria-label={t("workspaces.title")} className="space-y-6 text-sm">
      <div className="space-y-2">
        <h3 className="text-ui font-medium">{t("settings.sharing")}</h3>
        <p className="text-muted-foreground">{t("workspaces.description")}</p>
      </div>
      <Loaded query={state}>
        {(all) => (
          <>
            <Name all={all} />
            {all.facts && <HowItIs facts={all.facts} isHere />}
            <div className="space-y-3">
              <h4 className="font-medium">{t("workspaces.connected")}</h4>
              {all.connections.length === 0 && <p className="text-muted-foreground">{t("workspaces.none")}</p>}
              {all.connections.map((each) => (
                <Connection key={each.id} one={each} here={all.name} />
              ))}
            </div>
            {all.problem ? <p role="status">{all.problem}</p> : <Another all={all} />}
          </>
        )}
      </Loaded>
    </section>
  );
}

const Failed = ({ error }: Readonly<{ error: Error | null }>) =>
  error && (
    <p role="alert" className="text-destructive">
      {error.message}
    </p>
  );

function Name({ all }: Readonly<{ all: Workspaces }>) {
  const id = useId();
  const [name, setName] = useState(all.name);
  const rename = useRename();
  const fixed = all.connections.length > 0;
  return (
    <form
      className="space-y-1"
      onSubmit={(event) => {
        event.preventDefault();
        rename.mutate(name.trim(), { onSuccess: (now) => setName(now.name) });
      }}
    >
      <label htmlFor={id}>{t("workspaces.name")}</label>
      <div className="flex gap-2">
        <input
          id={id}
          className={FIELD}
          value={fixed ? all.name : name}
          maxLength={64}
          disabled={fixed}
          onChange={(event) => setName(event.target.value)}
        />
        {!fixed && name.trim() !== all.name && (
          <Button type="submit" size="sm" variant="outline" disabled={!name.trim() || rename.isPending}>
            {t("workspaces.save")}
          </Button>
        )}
      </div>
      {fixed && <p className="text-muted-foreground">{t("workspaces.nameFixed")}</p>}
      <Failed error={rename.error} />
    </form>
  );
}

/** What a press is about: hz takes these words from what the other side signed. */
function Facts({ address, shares }: Readonly<{ address: string; shares: Shares }>) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
      <dt className="text-muted-foreground">{t("workspaces.address")}</dt>
      <dd className="break-all">{address}</dd>
      <dt className="text-muted-foreground">{t("workspaces.shares")}</dt>
      <dd>{words(shares)}</dd>
    </dl>
  );
}

function Connection({ one, here }: Readonly<{ one: Workspace; here: string }>) {
  const accept = useAccept();
  const cut = useCut();
  const busy = accept.isPending || cut.isPending;
  const end = (label: string, icon = X) => (
    <PaneAction key="end" icon={icon} destructive disabled={busy} onClick={() => cut.mutate(one.id)}>
      {label}
    </PaneAction>
  );
  const card = (title: string, body: ReactNode, actions: ReactNode) => (
    <article aria-label={title} className={CARD}>
      <p className="font-medium">{title}</p>
      {body}
      <Failed error={accept.error ?? cut.error} />
      <PaneActions words="fit">{actions}</PaneActions>
    </article>
  );
  if (one.state === "invited") {
    const when = format.dateTime(one.until ?? "");
    return card(t("workspaces.codeOpen", { when }), null, end(t("workspaces.codeEnd")));
  }
  if (one.state === "asks") {
    return card(
      t("workspaces.asks", { name: one.name }),
      <>
        <Facts address={one.address} shares={one.shares} />
        <p className="text-muted-foreground">{t("workspaces.asksBody", { name: one.name })}</p>
      </>,
      [
        <PaneAction key="yes" icon={Link2} primary disabled={busy} onClick={() => accept.mutate(one)}>
          {t("workspaces.yes", { name: one.name })}
        </PaneAction>,
        end(t("workspaces.no")),
      ],
    );
  }
  if (one.state === "asked") {
    return card(
      t("workspaces.asked", { name: one.name }),
      <p className="text-muted-foreground">{t("workspaces.askedBody")}</p>,
      end(t("workspaces.no")),
    );
  }
  if (one.state === "ended") {
    return card(
      t("workspaces.ended", { name: one.name }),
      <p className="text-muted-foreground">{t("workspaces.endedBody")}</p>,
      end(t("workspaces.remove"), Trash2),
    );
  }
  return <Joined one={one} here={here} busy={busy} error={cut.error} onCut={() => cut.mutate(one.id)} />;
}

function Joined({
  one,
  here,
  busy,
  error,
  onCut,
}: Readonly<{ one: Workspace; here: string; busy: boolean; error: Error | null; onCut: () => void }>) {
  const [asking, setAsking] = useState(false);
  const titleId = useId();
  const question = useRef<HTMLDivElement>(null);
  usePaneFocus({ open: asking, pane: question, onClose: () => !busy && setAsking(false) });
  const away = one.heard ? t("workspaces.awaySince", { when: format.dateTime(one.heard) }) : t("workspaces.away");
  return (
    <article aria-label={one.name} className={CARD}>
      <p className="font-medium">{one.name}</p>
      <p role="status">
        {one.problem ? t("workspaces.problem", { problem: one.problem }) : one.there ? t("workspaces.there") : away}
      </p>
      <p className="text-muted-foreground">
        {one.shares === "everything"
          ? t("workspaces.has", { heinzels: one.heinzels, notes: one.notes })
          : t("workspaces.hasOnly")}
      </p>
      {one.facts && <HowItIs facts={one.facts} there={one.there} heard={one.heard} />}
      {one.waiting > 0 && (
        <p>{one.waiting === 1 ? t("workspaces.waitsOne") : t("workspaces.waits", { count: one.waiting })}</p>
      )}
      {one.shares === "handed-over" ? <HandHeinzels one={one} /> : <TogetherSwitches one={one} />}
      {one.shares === "everything" && <Chats one={one} here={here} />}
      {asking ? (
        <div
          ref={question}
          role="alertdialog"
          aria-modal="false"
          aria-labelledby={titleId}
          className="space-y-2 rounded-md border border-border p-3"
        >
          <p id={titleId} className="font-medium">
            {t("workspaces.cutAsk", { name: one.name })}
          </p>
          <p className="text-muted-foreground">{t("workspaces.cutBody")}</p>
          <Failed error={error} />
          <PaneActions align="end" words="all">
            <PaneAction key="keep" icon={X} disabled={busy} autoFocus onClick={() => setAsking(false)}>
              {t("workspaces.keep")}
            </PaneAction>
            <PaneAction key="cut" icon={Unlink} primary destructive disabled={busy} onClick={onCut}>
              {t("workspaces.cut")}
            </PaneAction>
          </PaneActions>
        </div>
      ) : (
        <PaneActions words="fit">
          <PaneAction key="cut" icon={Unlink} destructive onClick={() => setAsking(true)}>
            {t("workspaces.cut")}
          </PaneAction>
        </PaneActions>
      )}
    </article>
  );
}

/** The two switches for chats between these two (ADR 0243). Both are the person's own press, and either one ends it. */
function Chats({ one, here }: Readonly<{ one: Workspace; here: string }>) {
  const letIn = useLetChats(one);
  const show = useShowChats(one.id);
  const id = useId();
  const row = (key: string, label: string, hint: string, on: boolean, change: ReturnType<typeof useShowChats>) => (
    <div className="space-y-1">
      <div className="flex min-h-9 items-center justify-between gap-4">
        <span id={`${id}-${key}`}>{label}</span>
        <Switch
          labelledBy={`${id}-${key}`}
          describedBy={`${id}-${key}-hint`}
          on={on}
          disabled={change.isPending}
          onToggle={() => change.mutate(!on)}
        />
      </div>
      <p id={`${id}-${key}-hint`} className="text-muted-foreground">
        {hint}
      </p>
      <Failed error={change.error} />
    </div>
  );
  const { name } = one;
  return (
    <fieldset className="space-y-3">
      <legend className="font-medium">{t("workspaces.chats")}</legend>
      {row("let", t("workspaces.chatsLet", { name }), t("workspaces.chatsLetHint", { name }), one.lets_chats, letIn)}
      {one.lets_chats && one.chats_used && (
        <p className="text-muted-foreground">{t("workspaces.chatsUsed", { when: format.dateTime(one.chats_used) })}</p>
      )}
      {one.chats === "closed" ? (
        <p className="text-muted-foreground">{t("workspaces.chatsClosed", { name, here })}</p>
      ) : (
        row(
          "show",
          t("workspaces.chatsShow", { name }),
          t("workspaces.chatsShowHint", { name }),
          one.chats === "open",
          show,
        )
      )}
      {one.kept > 0 && <p>{one.kept === 1 ? t("workspaces.keptOne") : t("workspaces.kept", { count: one.kept })}</p>}
    </fieldset>
  );
}

/** What two computers of one person do together, each with a switch: Heinzels move, and the skills are the same. */
function TogetherSwitches({ one }: Readonly<{ one: Workspace }>) {
  const allow = useAllow(one.id);
  const id = useId();
  const row = (what: Together, words: string, on: boolean) => (
    <div className="flex min-h-9 items-center justify-between gap-4">
      <span id={`${id}-${what}`} className="font-medium">
        {words}
      </span>
      <Switch
        labelledBy={`${id}-${what}`}
        on={on}
        disabled={allow.isPending}
        onToggle={() => allow.mutate({ what, on: !on })}
      />
    </div>
  );
  return (
    <div className="space-y-1">
      {row("heinzels", t("workspaces.moves", { name: one.name }), one.moves_heinzels)}
      {row("skills", t("workspaces.skills", { name: one.name }), one.shares_skills)}
      {one.shares_skills && !one.skills_there && <p role="status">{t("workspaces.skillsOther", { name: one.name })}</p>}
      {one.shares_skills && one.skills_there && one.skills_also.length > 0 && (
        <p>{t("workspaces.skillsAlso", { name: one.name, others: one.skills_also.join(", ") })}</p>
      )}
      <p className="text-muted-foreground">{t("workspaces.skillsHint")}</p>
      <Failed error={allow.error} />
    </div>
  );
}

/** Which Heinzels of this workspace a workspace at work may write to; it learns their names and nothing else. */
function HandHeinzels({ one }: Readonly<{ one: Workspace }>) {
  const sessions = useHeinzelSessions();
  const hand = useHandOver(one.id);
  const id = useId();
  const living = sessions.data?.sessions?.filter((each) => each.state !== "retired") ?? [];
  if (living.length === 0) return null;
  return (
    <fieldset className="space-y-1">
      <legend className="font-medium">{t("workspaces.handHeinzels", { name: one.name })}</legend>
      {living.map((each) => {
        const on = one.handed_heinzels.includes(each.session_id);
        return (
          <div key={each.session_id} className="flex min-h-9 items-center justify-between gap-4">
            <span id={`${id}-${each.session_id}`}>{each.name}</span>
            <Switch
              labelledBy={`${id}-${each.session_id}`}
              on={on}
              disabled={hand.isPending}
              onToggle={() => hand.mutate({ kind: "heinzel", what: each.session_id, on: !on })}
            />
          </div>
        );
      })}
      <Failed error={hand.error} />
    </fieldset>
  );
}

function ShareChoice({ value, onSelect }: Readonly<{ value: Shares; onSelect: (value: Shares) => void }>) {
  return (
    <div className="space-y-1">
      <SegmentedControl<Shares>
        legend={t("workspaces.share")}
        segments={[
          { value: "everything", label: t("workspaces.everything"), icon: Files },
          { value: "handed-over", label: t("workspaces.handedOver"), icon: Hand },
        ]}
        value={value}
        onSelect={onSelect}
        selectOnArrow
      />
      <p className="text-muted-foreground">
        {t(value === "everything" ? "workspaces.everythingHint" : "workspaces.handedOverHint")}
      </p>
    </div>
  );
}

function Another({ all }: Readonly<{ all: Workspaces }>) {
  const [shares, setShares] = useState<Shares>("everything");
  return (
    <div className="space-y-4">
      <h4 className="font-medium">{t("workspaces.another")}</h4>
      {all.only_here && <p role="note">{t("workspaces.onlyHere")}</p>}
      <ShareChoice value={shares} onSelect={setShares} />
      <MakeCode shares={shares} all={all} />
      <HaveCode shares={shares} />
    </div>
  );
}

function MakeCode({ shares, all }: Readonly<{ shares: Shares; all: Workspaces }>) {
  const invite = useInvite();
  const [copied, setCopied] = useState(false);
  const id = useId();
  // A code that was used, or has ended, is of no use to anybody: it leaves the screen.
  const made = all.connections.some((each) => each.id === invite.data?.id && each.state === "invited")
    ? invite.data
    : undefined;
  const copy = async () => {
    await navigator.clipboard.writeText(made?.code ?? "");
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };
  return (
    <div className="space-y-2">
      <Button size="sm" variant="outline" disabled={invite.isPending} onClick={() => invite.mutate(shares)}>
        {t("workspaces.make")}
      </Button>
      <Failed error={invite.error} />
      {made && (
        <div className="space-y-1">
          <label htmlFor={id}>{t("workspaces.code")}</label>
          <div className="flex gap-2">
            <input
              id={id}
              readOnly
              className={`${FIELD} font-mono`}
              value={made.code}
              onFocus={(e) => e.target.select()}
            />
            <Button
              size="sm"
              variant="ghost"
              aria-label={t("workspaces.copy")}
              title={t("workspaces.copy")}
              onClick={() => void copy()}
            >
              {copied ? <Check aria-hidden className="size-4" /> : <Copy aria-hidden className="size-4" />}
              <span className="sr-only" role="status">
                {copied ? t("workspaces.copied") : ""}
              </span>
            </Button>
          </div>
          <p className="text-muted-foreground">{t("workspaces.codeHint", { when: format.dateTime(made.until) })}</p>
        </div>
      )}
    </div>
  );
}

function HaveCode({ shares }: Readonly<{ shares: Shares }>) {
  const id = useId();
  const [code, setCode] = useState("");
  const look = useLookAtCode();
  const join = useJoin();
  const offer = look.data;
  const start = () => {
    setCode("");
    look.reset();
  };
  const both: Shares = offer?.shares === "everything" ? shares : "handed-over";
  return (
    <div className="space-y-2">
      <form
        className="space-y-1"
        onSubmit={(event) => {
          event.preventDefault();
          join.reset();
          look.mutate(code.trim());
        }}
      >
        <label htmlFor={id}>{t("workspaces.have")}</label>
        <div className="flex gap-2">
          <input
            id={id}
            className={`${FIELD} font-mono`}
            value={code}
            placeholder="hz-connect-"
            autoComplete="off"
            spellCheck={false}
            aria-describedby={`${id}-hint`}
            onChange={(event) => {
              setCode(event.target.value);
              look.reset();
            }}
          />
          <Button type="submit" size="sm" variant="outline" disabled={!code.trim() || look.isPending}>
            {t("workspaces.look")}
          </Button>
        </div>
        <p id={`${id}-hint`} className="text-muted-foreground">
          {t("workspaces.haveHint")}
        </p>
      </form>
      <Failed error={look.error ?? join.error} />
      {offer && (
        <article aria-label={t("workspaces.offer", { name: offer.name })} className={CARD}>
          <p className="font-medium">{t("workspaces.offer", { name: offer.name })}</p>
          <Facts address={offer.address} shares={both} />
          {both !== shares && (
            <p className="text-muted-foreground">{t("workspaces.offerNarrow", { name: offer.name })}</p>
          )}
          <PaneActions words="fit">
            <PaneAction
              key="yes"
              icon={Link2}
              primary
              disabled={join.isPending}
              onClick={() => join.mutate({ code: code.trim(), shares }, { onSettled: start })}
            >
              {t("workspaces.yes", { name: offer.name })}
            </PaneAction>
            <PaneAction key="no" icon={X} disabled={join.isPending} onClick={start}>
              {t("workspaces.no")}
            </PaneAction>
          </PaneActions>
        </article>
      )}
    </div>
  );
}
