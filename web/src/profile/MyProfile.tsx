// What the person wants of every Heinzel: one text, saved with one press over the version that was on the screen. What
// somebody else wrote meanwhile is said and never written over, and words that are not saved are never lost unasked.
import { useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { useBlocker, useNavigate } from "react-router";
import { ApiError } from "@/api/client";
import { keys } from "@/api/keys";
import { useSetSetting } from "@/api/queries";
import { StableTextarea } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { registerReloadHold } from "@/features/runtime/updates/work";
import { ConfirmDialog } from "@/heinzel/page/ConfirmDialog";
import { when } from "@/heinzel/page/when";
import { reasonOf } from "@/heinzel/press";
import { type MessageKey, t } from "@/i18n";
import { noteAt } from "@/notes/links";
import { writer } from "@/notes/Notes";
import { useNote } from "@/notes/queries";
import { Noted } from "./Noted";
import {
  type FileOf,
  type ProfileView,
  useMyProfile,
  useOtherFiles,
  useSaveProfile,
  useTakeFile,
  useUndoProfile,
} from "./queries";

const EXAMPLES = ["mine.begin.talk", "mine.begin.like", "mine.begin.out"] as const;
const lettersOf = (text: string) => [...text.trim()].length;
const inWords = (count: number) => count.toLocaleString("en-GB");

type Draft = {
  text: string;
  /** The text it began with, and which one that was. */
  began: string;
  version: string;
  /** What a save names: that version, or the one of the note whose place it takes. */
  over: string;
};
const from = (now: ProfileView): Draft => ({
  text: now.text,
  began: now.text,
  version: now.version,
  over: now.version,
});

/** One plain line, and the press that helps. */
const Line = ({ children, press }: Readonly<{ children: ReactNode; press?: ReactNode }>) => (
  <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-l-2 border-warn pl-3 text-sm">
    <p className="min-w-0 flex-1 basis-56 [overflow-wrap:anywhere]">{children}</p>
    {press && <div className="flex flex-wrap gap-2">{press}</div>}
  </div>
);

function OnOff({ on }: Readonly<{ on: boolean }>) {
  const id = useId();
  const client = useQueryClient();
  const set = useSetSetting();
  const [now, setNow] = useState(on);
  const [was, setWas] = useState(on);
  if (was !== on) {
    setWas(on);
    setNow(on);
  }
  const turn = () => {
    setNow(!now);
    set.mutate(
      { key: "hz.heinzel_profile", value: String(!now) },
      {
        onError: () => setNow(now),
        onSettled: () => client.invalidateQueries({ queryKey: keys.heinzel.person("text") }),
      },
    );
  };
  return (
    <div className="flex flex-col gap-1 text-sm">
      <div className="flex min-h-11 items-center justify-between gap-4">
        <span id={id}>{t("mine.on")}</span>
        <Switch labelledBy={id} on={now} disabled={set.isPending} onToggle={turn} />
      </div>
      {!now && <p className="text-muted-foreground">{t("mine.off")}</p>}
      {set.isError && <p role="alert">{t("mine.failed", { reason: reasonOf(set.error) })}</p>}
    </div>
  );
}

/** Its file and who changed it, for whoever wants to know. */
function About({ now }: Readonly<{ now: ProfileView }>) {
  const note = useNote(now.note).data;
  return (
    <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
      <dt className="text-muted-foreground">{t("mine.file")}</dt>
      <dd className="select-all [overflow-wrap:anywhere]">{now.file}</dd>
      {note && note.versions.length > 1 && (
        <>
          <dt className="text-muted-foreground">{t("mine.changes")}</dt>
          <dd>
            <ul>
              {note.versions.map((one) => (
                <li key={one.number}>{t("notes.by", { who: writer(one.by), when: when(one.at) ?? "" })}</li>
              ))}
            </ul>
          </dd>
        </>
      )}
    </dl>
  );
}

/** What the person told another program already: a press reads that one file into the field. */
function Elsewhere({ onTake, busy }: Readonly<{ onTake: (of: FileOf) => void; busy: boolean }>) {
  const files = useOtherFiles().data?.files ?? [];
  return files.map(({ of }) => (
    <div key={of} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm">
      <p className="min-w-0 flex-1 basis-56 text-muted-foreground">{t(`mine.found.${of}`)}</p>
      <Button
        data-pane-action
        type="button"
        disabled={busy}
        aria-label={`${t("mine.found.take")}: ${of}`}
        onClick={() => onTake(of)}
      >
        {t("mine.found.take")}
      </Button>
    </div>
  ));
}

export function MyProfile() {
  const { data: now, error } = useMyProfile();
  if (now) return <Wants now={now} />;
  // An hz from before there was one: the page has the facts alone.
  if (error instanceof ApiError && error.status === 404) return null;
  return error ? <p role="alert">{t("mine.failed", { reason: reasonOf(error) })}</p> : null;
}

function Wants({ now }: Readonly<{ now: ProfileView }>) {
  const id = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  const navigate = useNavigate();
  const [draft, setDraft] = useState(() => from(now));
  const [said, setSaid] = useState<MessageKey | null>(null);
  const [save, undo, take] = [useSaveProfile(), useUndoProfile(), useTakeFile()];
  const dirty = draft.text.trim() !== draft.began.trim();
  if (!dirty && draft.version !== now.version) setDraft(from(now));
  const busy = save.isPending || undo.isPending || take.isPending;
  // While a press of this page is on its way, the new version is its own.
  const elsewhere = dirty && !busy && draft.version !== now.version;
  const letters = lettersOf(draft.text);
  const over = letters - now.most;
  // Words nobody has saved yet hold off the reload an automatic update needs, and ask before another page opens.
  useEffect(() => registerReloadHold(() => dirty && "words"), [dirty]);
  const leaving = useBlocker(
    ({ currentLocation, nextLocation }) => dirty && currentLocation.pathname !== nextLocation.pathname,
  );
  const write = (text: string) => {
    setSaid(null);
    setDraft((one) => ({ ...one, text }));
  };
  /** Another text for the field, not saved; `version`: whose place it takes. */
  const put = (text: string, version = draft.over) => {
    setSaid(null);
    setDraft((one) => ({ ...one, text, over: version }));
    field.current?.focus();
  };
  /** What was typed while the press was on its way stays, over the text as it is now. */
  const settled = (words: MessageKey) => (then: ProfileView) => {
    setDraft((one) => (one.text === draft.text ? from(then) : { ...from(then), text: one.text }));
    setSaid(words);
  };
  const send = () => save.mutate({ text: draft.text, version: draft.over }, { onSuccess: settled("mine.saved") });
  const begin = (heading: (typeof EXAMPLES)[number]) => {
    put(`${draft.text.trim() ? `${draft.text.trimEnd()}\n\n` : ""}## ${t(heading)}\n\n`);
    requestAnimationFrame(() =>
      field.current?.setSelectionRange(field.current.value.length, field.current.value.length),
    );
  };
  const examples = now.text.trim() || now.beside ? [] : EXAMPLES.filter((one) => !draft.text.includes(t(one)));
  // Only the text of that note, put into the field, may take its place; until then the way to it stays in sight.
  const beside = dirty && draft.over === now.beside?.version ? null : now.beside;
  const failed = save.error ?? undo.error ?? take.error;
  return (
    <section aria-labelledby={`${id}h`} className="flex flex-col gap-4">
      <h2 id={`${id}h`} className="text-base font-semibold">
        {t("mine.wants")}
      </h2>
      <p id={`${id}w`} className="-mt-2 text-sm text-muted-foreground">
        {t("mine.who")}
      </p>
      {elsewhere && (
        <Line
          press={
            <>
              <Button data-pane-action type="button" onClick={() => setDraft(from(now))}>
                {t("mine.elsewhere.take")}
              </Button>
              <Button
                data-pane-action
                type="button"
                onClick={() => {
                  save.reset();
                  setDraft({ ...draft, began: now.text, version: now.version, over: now.version });
                }}
              >
                {t("mine.elsewhere.keep")}
              </Button>
            </>
          }
        >
          <span role="alert">{t("mine.elsewhere", { who: writer(now.by) })}</span>
        </Line>
      )}
      {beside && (
        <Line
          press={
            <Button
              data-pane-action
              type="button"
              onClick={() => {
                save.reset();
                const typed = dirty ? draft.text.trim() : "";
                put(typed ? `${beside.text}\n\n${typed}` : beside.text, beside.version);
              }}
            >
              {t("mine.beside.take")}
            </Button>
          }
        >
          {t("mine.beside")}
        </Line>
      )}
      {now.other && (
        <Line
          press={
            <Button data-pane-action type="button" onClick={() => navigate(noteAt(now.other))}>
              {t("mine.other.look")}
            </Button>
          }
        >
          {t("mine.other")}
        </Line>
      )}
      {now.keys && !dirty && <Line>{t("mine.keys")}</Line>}
      {now.over > 0 && !dirty && <Line>{t("mine.long")}</Line>}
      {take.data && dirty && (
        <Line>
          {t("mine.found.read", { file: take.data.file })}
          {take.data.others.length > 0 && ` ${t("mine.found.others", { files: take.data.others.join(", ") })}`}
        </Line>
      )}
      <form
        className="flex flex-col gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (dirty && over <= 0 && !busy) send();
        }}
      >
        <StableTextarea
          ref={field}
          aria-labelledby={`${id}h`}
          aria-describedby={`${id}w ${id}c`}
          value={draft.text}
          rows={8}
          grows
          onValue={write}
          className="w-full resize-none rounded-lg border border-border bg-input px-3 py-2.5 text-base leading-relaxed"
        />
        {examples.length > 0 && (
          <div className="flex flex-col gap-2 text-sm">
            <p>{t("mine.begin")}</p>
            <ul className="flex flex-col gap-2">
              {examples.map((one) => (
                <li key={one} className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <Button data-pane-action type="button" onClick={() => begin(one)}>
                    {t(one)}
                  </Button>
                  <span className="min-w-0 flex-1 basis-56 text-muted-foreground">{t(`${one}.like`)}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <Button data-pane-action type="submit" variant="solid" disabled={!dirty || over > 0 || busy}>
            {t(save.isPending ? "mine.saving" : "mine.save")}
          </Button>
          {now.undo && (
            <Button
              data-pane-action
              type="button"
              disabled={dirty || busy}
              onClick={() => undo.mutate(now.version, { onSuccess: settled("mine.undone") })}
            >
              {t("mine.undo")}
            </Button>
          )}
          <p id={`${id}c`} className="ml-auto text-right text-sm text-muted-foreground tabular-nums">
            {over > 0 && (
              <span className="block text-warn">
                {over === 1 ? t("mine.over1") : t("mine.over", { count: inWords(over) })}
              </span>
            )}
            {t("mine.count", { count: inWords(letters), most: inWords(now.most) })}
          </p>
        </div>
        {failed && !elsewhere && <p role="alert">{t("mine.failed", { reason: reasonOf(failed) })}</p>}
        <p role="status" className="text-sm text-muted-foreground empty:hidden">
          {said && !dirty
            ? t(said === "mine.saved" && !now.on ? "mine.saved.off" : said)
            : now.at && !dirty && t("mine.by", { who: writer(now.by), when: when(now.at) ?? "" })}
        </p>
      </form>
      <Noted version={now.version} writing={dirty} />
      <Elsewhere
        busy={busy}
        onTake={(of) =>
          take.mutate(of, {
            onSuccess: ({ text }) => put(draft.text.trim() ? `${draft.text.trimEnd()}\n\n${text}` : text),
          })
        }
      />
      <OnOff on={now.on} />
      {now.note && <About now={now} />}
      {leaving.state === "blocked" && (
        <ConfirmDialog
          title={t("mine.leave.title")}
          confirm={t("mine.leave.yes")}
          cancel={t("mine.leave.no")}
          opener={field}
          destructive
          onCancel={() => leaving.reset()}
          onConfirm={() => leaving.proceed()}
        >
          <p>{t("mine.leave.words")}</p>
        </ConfirmDialog>
      )}
    </section>
  );
}
