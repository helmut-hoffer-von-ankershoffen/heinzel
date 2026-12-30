// One note: its text, where its links lead and what links to it, who changed it, and what the person can do with it.
import { ArrowLeft, Check, Pencil, RotateCcw, Trash2, Undo2 } from "lucide-react";
import { useId, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { Loaded, Page } from "@/components/common";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Prose } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { NavRow } from "@/components/ui/nav-row";
import { when } from "@/heinzel/page/when";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { withFiles } from "./fileLinks";
import { linked, noteAt } from "./links";
import { NoteEditor } from "./NoteEditor";
import { FILE_PARTS, NoteFiles } from "./NoteFiles";
import { origin, writer } from "./Notes";
import { type Note, type NoteLink, useBringBack, useDeleteNote, useNote, useSaveNote, useUndoNote } from "./queries";
import { Sources, Standing } from "./Standing";

function Links({ title, links }: Readonly<{ title: string; links: NoteLink[] }>) {
  const navigate = useNavigate();
  const heading = useId();
  if (links.length === 0) return null;
  return (
    <section aria-labelledby={heading}>
      <h2 id={heading} className="text-sm font-medium">
        {title}
      </h2>
      <ul>
        {links.map((one) => {
          const words = (
            <>
              <span className="w-full break-words">
                {one.title}
                {(one.deleted || !one.note) && (
                  <span className="text-muted-foreground">
                    {" "}
                    ({t(one.deleted ? "note.inTrash" : "note.notWritten")})
                  </span>
                )}
              </span>
              {one.around && (
                <span className="line-clamp-2 w-full break-words text-xs text-muted-foreground">{one.around}</span>
              )}
            </>
          );
          return (
            <li key={`${one.workspace}/${one.title}/${one.around}`}>
              {one.note ? (
                <NavRow
                  onClick={() => one.note && navigate(noteAt(one.note))}
                  className="-mx-2 h-auto w-auto flex-col items-start gap-0.5 px-2 py-2 text-left text-sm"
                >
                  {words}
                </NavRow>
              ) : (
                <div className="flex flex-col py-2 text-sm">{words}</div>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function TheNote({ note }: Readonly<{ note: Note }>) {
  const { row } = note;
  const navigate = useNavigate();
  const [editing, setEditing] = useState(false);
  const versions = useId();
  const [remove, bringBack, undo, save] = [useDeleteNote(), useBringBack(), useUndoNote(), useSaveNote()];
  const failed = [remove, bringBack, undo, save].find((one) => one.isError);
  const busy = [remove, bringBack, undo, save].some((one) => one.isPending);
  if (editing) return <NoteEditor note={note} onDone={() => setEditing(false)} />;
  const own = withFiles(note.text, note.files ?? []);
  const text = linked(own, [...note.links_to]);
  return (
    <article className="flex flex-col gap-5">
      <header className="flex flex-col gap-1">
        <h2 className="break-words text-xl font-semibold">{row.title}</h2>
        <p className="text-sm text-muted-foreground">{origin(row)}</p>
        {row.tags.length > 0 && (
          <ul className="flex flex-wrap gap-1.5 pt-1">
            {row.tags.map((tag) => (
              <li key={tag} className="max-w-full">
                <Button
                  type="button"
                  size="sm"
                  data-pane-action
                  onClick={() => navigate(`/heinzel/notes?tag=${encodeURIComponent(tag)}`)}
                  className="max-w-full rounded-full font-normal"
                >
                  <span className="truncate">#{tag}</span>
                </Button>
              </li>
            ))}
          </ul>
        )}
      </header>
      {row.away && (
        <p role="status" className="text-sm">
          {t("note.deleted")}
        </p>
      )}
      {!row.mine && <p className="text-sm text-muted-foreground">{t("note.copy", { place: row.workspace })}</p>}
      {row.mark.strangers && (
        <div className="flex flex-wrap items-center gap-x-2 text-sm">
          <p className="text-warn">{t("note.strangers")}</p>
          {row.mine && !row.away && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              data-pane-action
              disabled={busy}
              onClick={() => save.mutate({ note: row.note, text: note.text, version: note.version, checked: true })}
            >
              <Check aria-hidden />
              {t("note.fine")}
            </Button>
          )}
        </div>
      )}
      <Standing note={note} />
      {note.text.trim() ? (
        // What a stranger may have written leads nowhere in hz, and no command of a note can be run from here.
        // Its files are the person's own, so they are shown all the same.
        <NoteFiles files={note.files ?? []} place={row.workspace} marked={row.mark.strangers}>
          <Prose small={row.mark.strangers} state="cut" own={FILE_PARTS}>
            {row.mark.strangers ? own : text}
          </Prose>
        </NoteFiles>
      ) : (
        <p className="text-sm text-muted-foreground">{t("note.empty")}</p>
      )}
      {failed?.error && (
        <p role="alert" className="text-sm">
          {t("notes.failed", { reason: reasonOf(failed.error) })}
        </p>
      )}
      {row.mine && (
        <PaneActions words="fit">
          {row.away ? (
            <PaneAction icon={RotateCcw} disabled={busy} onClick={() => bringBack.mutate(row.note)}>
              {t("notes.bringBack")}
            </PaneAction>
          ) : (
            <>
              <PaneAction icon={Pencil} disabled={busy} onClick={() => setEditing(true)}>
                {t("note.edit")}
              </PaneAction>
              {row.kind === "Note" &&
                row.by.name !== "" &&
                !row.mark.strangers &&
                note.standing.tier !== "human-reviewed" && (
                  <PaneAction
                    icon={Check}
                    disabled={busy}
                    onClick={() =>
                      save.mutate({ note: row.note, text: note.text, version: note.version, checked: true })
                    }
                  >
                    {t("note.right")}
                  </PaneAction>
                )}
              <PaneAction icon={Trash2} disabled={busy} onClick={() => remove.mutate(row.note)}>
                {t("note.delete")}
              </PaneAction>
              {note.can_undo && note.versions.length > 1 && (
                <PaneAction icon={Undo2} disabled={busy} onClick={() => undo.mutate(row.note)}>
                  {t("note.undoLast")}
                </PaneAction>
              )}
            </>
          )}
        </PaneActions>
      )}
      <Sources note={note} />
      <Links title={t("note.linksTo")} links={note.links_to} />
      <Links title={t("note.linkedFrom")} links={note.linked_from} />
      {note.versions.length > 1 && (
        <section aria-labelledby={versions}>
          <h2 id={versions} className="text-sm font-medium">
            {t("note.versions")}
          </h2>
          <ul className="pt-1 text-sm text-muted-foreground">
            {note.versions.map((one) => (
              <li key={one.number} className="py-0.5">
                {t("notes.by", { who: writer(one.by), when: when(one.at) ?? "" })}
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}

export function NotePage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const query = useNote(id);
  return (
    <Page title={query.data?.row.title ?? t("nav.notes")}>
      <Button
        type="button"
        variant="ghost"
        data-pane-action
        onClick={() => navigate("/heinzel/notes")}
        className="-mt-6 -ml-3 self-start text-muted-foreground"
      >
        <ArrowLeft aria-hidden />
        {t("note.back")}
      </Button>
      <Loaded query={query}>{(note) => <TheNote key={note.row.note} note={note} />}</Loaded>
    </Page>
  );
}
