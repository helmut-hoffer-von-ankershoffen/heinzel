// The changelog as a list: each version with its day, its plain sentences and its changes. The version pane of the
// status bar and the dialog "What's new" both show it, from the same answer as `hz system changelog news`.
import { useEffect, useRef, useState } from "react";
import type { SchemaChange, SchemaPlainNotes } from "@/api/client";
import { RowLink } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { shownVersion, t } from "@/i18n";
import { releaseTime } from "@/lib/releaseTime";

/** Versions shown at once; the ones before them follow on a press, so that the keyboard gets past their links. */
const STEP = 10;

/** One change as it was merged, with its pull request as a link. */
function ChangeLine({ change }: Readonly<{ change: SchemaChange }>) {
  const number = change.number == null ? null : `#${change.number}`;
  return (
    <li>
      {change.place && <span className="text-muted-foreground">{change.place}: </span>}
      {change.title}{" "}
      {number && change.url ? (
        <RowLink href={change.url} label={t("changelog.pull", { number })}>
          {number}
        </RowLink>
      ) : (
        number
      )}
    </li>
  );
}

/** The changes under what they are, in the order of the changelog, which has each kind together. */
function byKind(changes: readonly SchemaChange[]): [string, SchemaChange[]][] {
  const kinds = new Map<string, SchemaChange[]>();
  for (const change of changes) kinds.set(change.kind, [...(kinds.get(change.kind) ?? []), change]);
  return [...kinds];
}

function Version({ notes, heading }: Readonly<{ notes: SchemaPlainNotes; heading?: React.Ref<HTMLHeadingElement> }>) {
  const day = releaseTime(null, notes.day);
  const sentences = notes.sentences ?? [];
  const changes = notes.changes ?? [];
  return (
    <section className="mb-5 [overflow-wrap:anywhere]">
      <h3 ref={heading} tabIndex={heading ? -1 : undefined} className="font-medium outline-none">
        {shownVersion(notes.version)}{" "}
        {day && <span className="text-[0.9em] font-normal text-muted-foreground">{day}</span>}
      </h3>
      {sentences.length > 0 && (
        <ul className="mt-1 list-disc space-y-1 pl-5">
          {sentences.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      {byKind(changes).map(([kind, listed]) => (
        <div key={kind} className="mt-2">
          <h4 className="text-muted-foreground">{kind || t("changelog.changes")}</h4>
          <ul className="mt-0.5 list-disc space-y-1 pl-5">
            {listed.map((change) => (
              <ChangeLine key={`${change.number} ${change.place} ${change.title}`} change={change} />
            ))}
          </ul>
        </div>
      ))}
      {sentences.length + changes.length === 0 && (
        <p className="mt-1 text-muted-foreground">{t("changelog.nothing")}</p>
      )}
    </section>
  );
}

/** The versions, newest first: the first ones at once, and as many again with each press. */
export function ChangelogVersions({ versions }: Readonly<{ versions: readonly SchemaPlainNotes[] }>) {
  const [shown, setShown] = useState(STEP);
  const next = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (shown === STEP) return;
    next.current?.focus({ preventScroll: true }); // go on reading with the first of them, at the top
    next.current?.scrollIntoView?.({ block: "start" });
  }, [shown]);
  return (
    <>
      {versions.slice(0, shown).map((notes, index) => (
        <Version
          key={notes.version}
          notes={notes}
          heading={shown > STEP && index === shown - STEP ? next : undefined}
        />
      ))}
      {versions.length > shown && (
        <div data-view-controls="" className="pb-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="pointer-coarse:h-11"
            onClick={() => setShown(shown + STEP)}
          >
            {t("changelog.earlier")}
          </Button>
        </div>
      )}
    </>
  );
}
