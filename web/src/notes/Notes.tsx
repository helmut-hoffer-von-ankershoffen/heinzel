// The notes the Heinzels and the person share: search, tags and the list; the trash behind it; and beside them the
// files that were changed in the shared folder, where Heinzels work with files at all.
import { FileText, Hash, List, NotebookPen, Plus, RotateCcw, Share2, Trash2 } from "lucide-react";
import { type ReactNode, useDeferredValue, useId, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { Empty, Loaded, Page } from "@/components/common";
import { Button } from "@/components/ui/button";
import { MoreLine, NavRow } from "@/components/ui/nav-row";
import { SearchField } from "@/components/ui/search-field";
import { SegmentedControl } from "@/components/ui/segmented";
import { ConfirmDialog } from "@/heinzel/page/ConfirmDialog";
import { when } from "@/heinzel/page/when";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { useSearchParams } from "@/lib/address";
import { cn } from "@/lib/utils";
import { useTopics } from "@/topics/queries";
import { Topics } from "@/topics/Topics";
import { Files } from "./Files";
import { noteAt } from "./links";
import { NoteEditor } from "./NoteEditor";
import { NoteNet } from "./NoteNet";
import { type NoteList, type NoteRow, useBringBack, useDropNote, useFilesAble, useNotes, useUndoJoin } from "./queries";

const PAGE = 50;
const MOST = 200;
/** So many tags stand by themselves; the others come with one press. */
const TAGS = 12;

/** Who wrote it; and if others passed on that you want it noted, through whom. */
export function writer({ name, heinzel, through }: NoteRow["by"]): string {
  const who = name || (heinzel ? "Heinzel" : t("notes.you"));
  return through?.length ? t("notes.through", { who, names: through.join(", ") }) : who;
}

/** Who wrote it last and when; from another workspace also where. */
export function origin({ by, at, mine, workspace }: NoteRow): string {
  const said = { who: writer(by), when: when(at) ?? "" };
  return mine ? t("notes.by", said) : t("notes.from", { ...said, place: workspace });
}

function Row({ row }: Readonly<{ row: NoteRow }>) {
  const navigate = useNavigate();
  return (
    <li>
      <NavRow
        onClick={() => navigate(noteAt(row.note))}
        className="h-auto flex-col items-start gap-0.5 px-3 py-2.5 text-left"
      >
        <span className="w-full break-words font-medium">{row.title}</span>
        {row.begins && <span className="line-clamp-2 w-full break-words text-sm">{row.begins}</span>}
        <span className="w-full break-words text-xs text-muted-foreground">
          {[
            origin(row),
            ...row.tags.map((tag) => `#${tag}`),
            row.links > 0 && t(row.links === 1 ? "notes.links1" : "notes.links", { count: row.links }),
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </NavRow>
    </li>
  );
}

/** One that was deleted: back again with a press, or gone for good after a question. */
function Thrown({ row, onDrop }: Readonly<{ row: NoteRow; onDrop: (row: NoteRow, from: HTMLElement) => void }>) {
  const back = useBringBack();
  return (
    <li className="flex flex-wrap items-center gap-x-2 px-3 py-1.5">
      <div className="min-w-0 flex-1 basis-48">
        <p className="break-words font-medium">{row.title}</p>
        <p className="text-xs text-muted-foreground">{origin(row)}</p>
      </div>
      {row.mine && (
        <>
          <Button
            type="button"
            variant="ghost"
            data-pane-action
            disabled={back.isPending}
            aria-label={t("notes.bringBackIt", { title: row.title })}
            onClick={() => back.mutate(row.note)}
          >
            <RotateCcw aria-hidden />
            {t("notes.bringBack")}
          </Button>
          <Button
            type="button"
            variant="ghost"
            data-pane-action
            aria-label={t("notes.dropIt", { title: row.title })}
            onClick={(event) => onDrop(row, event.currentTarget)}
          >
            <Trash2 aria-hidden />
            {t("notes.drop")}
          </Button>
        </>
      )}
      {back.isError && (
        <p role="alert" className="w-full text-sm">
          {t("notes.failed", { reason: reasonOf(back.error) })}
        </p>
      )}
    </li>
  );
}

const CHIP = cn(
  "relative inline-flex h-8 max-w-full cursor-pointer items-center gap-1 rounded-full border border-border bg-card px-3",
  "text-xs hover:bg-accent pointer-coarse:h-11 has-[:checked]:bg-accent has-[:checked]:font-medium",
  "has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring",
);

/** One tag at a time, or any: the first choice takes the tag away again. */
export function Tags({ list, tag, onTag }: Readonly<{ list: NoteList; tag: string; onTag: (tag: string) => void }>) {
  const [all, setAll] = useState(false);
  const group = useId();
  if (list.tags.length === 0) return null;
  const shown = all ? list.tags : list.tags.filter((one, index) => index < TAGS || one.tag === tag);
  const choice = (value: string, words: ReactNode) => (
    <label key={value} data-pane-action className={CHIP}>
      <input type="radio" name={group} className="sr-only" checked={tag === value} onChange={() => onTag(value)} />
      {words}
    </label>
  );
  return (
    <fieldset className="flex flex-wrap items-center gap-1.5">
      <legend className="sr-only">{t("notes.tags")}</legend>
      {choice("", t("notes.anyTag"))}
      {shown.map((one) =>
        choice(
          one.tag,
          <>
            <span className="truncate">#{one.tag}</span>{" "}
            <span className="text-muted-foreground tabular-nums">{one.notes}</span>
          </>,
        ),
      )}
      {shown.length < list.tags.length && (
        <Button type="button" variant="ghost" size="sm" data-pane-action onClick={() => setAll(true)}>
          {t("notes.allTags")}
        </Button>
      )}
    </fieldset>
  );
}

/** The files in the folder that count as no notes, and why. */
export function NoNotes({ list }: Readonly<{ list: NoteList }>) {
  const lines = [
    ["notes.unread", list.unread],
    ["notes.calledAsLists", list.called_as_lists],
  ] as const;
  return lines.map(
    ([says, files]) =>
      files.length > 0 && (
        <p key={says} className="break-words text-sm text-muted-foreground">
          {t(says, { files: files.join(", ") })}
        </p>
      ),
  );
}

function TheNotes() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const away = params.get("show") === "trash";
  const tag = params.get("tag") ?? "";
  const [words, setWords] = useState(params.get("words") ?? "");
  const [limit, setLimit] = useState(PAGE);
  const [writing, setWriting] = useState(false);
  const [dropping, setDropping] = useState<NoteRow | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  const heading = useRef<HTMLDivElement>(null);
  const drop = useDropNote();
  const undoJoin = useUndoJoin();
  const picture = !away && params.get("as") === "picture";
  const query = useNotes({ words: useDeferredValue(words.trim()), tag, away, limit: picture ? MOST : limit });
  const set = (name: string, value: string) => {
    setLimit(PAGE);
    setParams(
      (now) => {
        if (value) now.set(name, value);
        else now.delete(name);
        return now;
      },
      { replace: true },
    );
  };
  if (writing)
    return (
      <NoteEditor
        onDone={(note) => {
          setWriting(false);
          if (note) navigate(noteAt(note.row.note));
        }}
      />
    );
  return (
    <div className="flex flex-col gap-4">
      {away ? (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm text-muted-foreground">{t("notes.trash.intro")}</p>
          <Button type="button" variant="ghost" data-pane-action onClick={() => set("show", "")}>
            {t("notes.trash.back")}
          </Button>
        </div>
      ) : (
        <div className="flex items-center gap-2">
          <SearchField
            label={t("notes.search")}
            placeholder={t("notes.search")}
            value={words}
            onChange={(event) => {
              setWords(event.target.value);
              setLimit(PAGE);
            }}
            className="min-w-0 flex-1 pointer-coarse:min-h-11"
          />
          <Button type="button" data-pane-action onClick={() => setWriting(true)} className="shrink-0">
            <Plus aria-hidden />
            {t("notes.new")}
          </Button>
        </div>
      )}
      <Loaded query={query}>
        {(list) => (
          <div ref={heading} tabIndex={-1} className="flex flex-col gap-4 outline-none">
            {!away && <Tags list={list} tag={tag} onTag={(one) => set("tag", one)} />}
            {!away &&
              list.joins.slice(0, 1).map((join) => (
                <p key={join.join} className="flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground">
                  {t("notes.joined", { old: join.old, new: join.new })}
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    data-pane-action
                    disabled={undoJoin.isPending}
                    onClick={() => undoJoin.mutate(join.join)}
                  >
                    {t("notes.undo")}
                  </Button>
                </p>
              ))}
            {!away && list.kept > 1 && (
              <SegmentedControl
                legend={t("net.view")}
                segments={[
                  { value: "list" as const, label: t("net.list"), icon: List },
                  { value: "picture" as const, label: t("net.picture"), icon: Share2 },
                ]}
                value={picture ? "picture" : "list"}
                onSelect={(next) => set("as", next === "picture" ? next : "")}
                selectOnArrow
              />
            )}
            {picture && list.notes.length > 0 ? (
              <NoteNet
                tag={words.trim() ? "" : tag}
                found={words.trim() || tag ? new Set(list.notes.map(({ note }) => note)) : null}
              />
            ) : list.notes.length === 0 ? (
              <Empty
                text={t(away ? "notes.trash.none" : words.trim() || tag ? "notes.noneFound" : "notes.none")}
                gnome={away ? undefined : {}}
              />
            ) : (
              <section aria-label={t(away ? "notes.trash" : "notes.list")}>
                <p role="status" className="px-3 pb-1 text-xs text-muted-foreground">
                  {t(list.found === 1 ? "notes.count1" : "notes.count", { count: list.found })}
                </p>
                <ul className="divide-y divide-border">
                  {list.notes.map((row) =>
                    away ? (
                      <Thrown
                        key={row.note}
                        row={row}
                        onDrop={(one, from) => {
                          opener.current = from;
                          setDropping(one);
                        }}
                      />
                    ) : (
                      <Row key={row.note} row={row} />
                    ),
                  )}
                </ul>
                {list.found > list.notes.length && limit < MOST && (
                  <MoreLine open={false} onClick={() => setLimit(Math.min(limit + PAGE, MOST))}>
                    {t("notes.more")}
                  </MoreLine>
                )}
              </section>
            )}
            <NoNotes list={list} />
            {!away && (
              <Button
                type="button"
                variant="ghost"
                data-pane-action
                onClick={() => {
                  setWords("");
                  set("tag", "");
                  set("show", "trash");
                }}
                className="self-start text-muted-foreground"
              >
                <Trash2 aria-hidden />
                {t("notes.trash")}
              </Button>
            )}
          </div>
        )}
      </Loaded>
      {[drop, undoJoin].map(
        (one, index) =>
          one.isError && (
            <p key={index === 0 ? "drop" : "join"} role="alert" className="text-sm">
              {t("notes.failed", { reason: reasonOf(one.error) })}
            </p>
          ),
      )}
      {dropping && (
        <ConfirmDialog
          title={t("notes.drop.title", { title: dropping.title })}
          confirm={t("notes.drop")}
          cancel={t("notes.cancel")}
          opener={opener}
          destructive
          busy={drop.isPending}
          onCancel={() => setDropping(null)}
          onConfirm={() =>
            drop.mutate(dropping.note, {
              onSettled: () => {
                opener.current = heading.current;
                setDropping(null);
              },
            })
          }
        >
          <p>{t("notes.drop.words")}</p>
        </ConfirmDialog>
      )}
    </div>
  );
}

type View = "notes" | "topics" | "files";
const WAY: Record<View, string> = {
  notes: "/heinzel/notes",
  topics: "/heinzel/topics",
  files: "/heinzel/notes?show=files",
};
const INTRO = { notes: "notes.intro", topics: "topics.intro", files: "files.intro" } as const;

/** What the crew shares: its notes, what is said in topics, and its files. An hz without one of them doesn't name it. */
export function Notes({ shows = "notes" }: Readonly<{ shows?: "notes" | "topics" }>) {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const able = useFilesAble();
  const talks = !useTopics().missing;
  const view: View = shows === "topics" ? "topics" : able && params.get("show") === "files" ? "files" : "notes";
  const segments = [
    { value: "notes" as const, label: t("notes.view.notes"), icon: NotebookPen },
    ...(talks ? [{ value: "topics" as const, label: t("topics.title"), icon: Hash }] : []),
    ...(able ? [{ value: "files" as const, label: t("notes.view.files"), icon: FileText }] : []),
  ];
  return (
    <Page title={t(view === "topics" ? "topics.title" : "nav.notes")} intro={t(INTRO[view])}>
      {segments.length > 1 && (
        <SegmentedControl
          legend={t("notes.view")}
          segments={segments}
          value={view}
          onSelect={(next) => navigate(WAY[next], { replace: true })}
          selectOnArrow
        />
      )}
      {view === "files" ? <Files /> : view === "topics" ? <Topics /> : <TheNotes />}
    </Page>
  );
}
