// How far a note holds, and what it is made from: only what the head of its file says, and nothing when it says nothing.
import { useId } from "react";
import { useNavigate } from "react-router";
import { RowLink } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { when } from "@/heinzel/page/when";
import { t } from "@/i18n";
import { noteAt } from "./links";
import type { Note } from "./queries";

const OWNER = "human:owner";
const OUTSIDE = /^https?:\/\//i;

const day = (said: string) => {
  const at = new Date(said);
  return Number.isNaN(at.getTime())
    ? said
    : at.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
};
const nameOf = (by: string) => (by === OWNER ? t("notes.you") : by.replace(/^human:/, ""));

/** Who confirmed the text as it is now; nothing where the person wrote it themselves, for the line above says so. */
function confirmed({ standing, row }: Note): string | null {
  const now = standing.checks.find((one) => one.current && (one.person || standing.tier !== "human-reviewed"));
  if (!now) return standing.checks.length > 0 ? t("note.confirmedBefore") : null;
  if (now.by === OWNER && !row.by.name) return null;
  const said = { who: nameOf(now.by), when: when(now.at) ?? "" };
  return t(now.person ? "note.confirmed" : "note.confirmedByProgram", said);
}

export function Standing({ note }: Readonly<{ note: Note }>) {
  const navigate = useNavigate();
  const { status, fresh, stale_after, instead } = note.standing;
  const checked = confirmed(note);
  const state =
    status === "draft"
      ? t("note.draft")
      : status === "deprecated"
        ? t("note.retired")
        : status !== "stable" && t("note.state", { state: status });
  if (!state && !fresh && !checked) return null;
  return (
    <div className="flex flex-col gap-1 text-sm">
      {state && (
        <p className={status === "draft" ? "text-muted-foreground" : "text-warn"}>
          {state}{" "}
          {instead?.note && (
            <Button
              type="button"
              variant="ghost"
              data-pane-action
              onClick={() => instead.note && navigate(noteAt(instead.note))}
              className="h-auto max-w-full whitespace-normal px-1 py-0 text-left text-foreground underline"
            >
              {t("note.instead", { title: instead.title })}
            </Button>
          )}
        </p>
      )}
      {fresh && (
        <p className={fresh === "fresh" ? "text-muted-foreground" : "text-warn"}>
          {t(`note.look.${fresh}`, { day: day(stale_after) })}
        </p>
      )}
      {checked && <p className="text-muted-foreground">{checked}</p>}
    </div>
  );
}

export function Sources({ note }: Readonly<{ note: Note }>) {
  const heading = useId();
  const { sources } = note.standing;
  if (sources.length === 0) return null;
  return (
    <section aria-labelledby={heading}>
      <h2 id={heading} className="text-sm font-medium">
        {t("note.sources")}
      </h2>
      <ul className="pt-1 text-sm">
        {sources.map((one) => {
          const words = one.title || one.resource;
          const more = [one.author, one.last_modified && t("note.sourceFrom", { day: day(one.last_modified) })];
          return (
            <li key={`${one.id}/${one.resource}`} className="break-words py-1">
              {OUTSIDE.test(one.resource) && !note.row.mark.strangers ? (
                <RowLink href={one.resource} label={words}>
                  {words}
                </RowLink>
              ) : (
                words
              )}
              <span className="text-muted-foreground">
                {more
                  .filter(Boolean)
                  .map((each) => `, ${each}`)
                  .join("")}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
