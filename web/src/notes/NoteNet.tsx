// The notes as a net: a line for each link, a tag lights up its notes, a press opens one.
import { useNavigate } from "react-router";
import { Loaded } from "@/components/common";
import { Net } from "@/components/net/Net";
import { t } from "@/i18n";
import { noteAt } from "./links";
import { type NoteGraph, useNoteGraph } from "./queries";

/** The page of a Heinzel is a note as well. It stands with that Heinzel, here as little as in the list. */
function ofNotes({ nodes, edges }: NoteGraph) {
  const pages = new Set(nodes.filter(({ kind }) => kind !== "Note").map(({ id }) => id));
  const lines = edges.filter(({ source, target }) => !pages.has(source) && !pages.has(target));
  const ends = new Set(lines.flatMap(({ source, target }) => [source, target]));
  // What is not written yet is there only for the note that names it.
  return { lines, dots: nodes.filter(({ id, missing }) => !pages.has(id) && (!missing || ends.has(id))) };
}

/** `found`: the notes a search or a tag has chosen, lit up among the others; null when nothing is chosen. */
export function NoteNet({ tag, found }: Readonly<{ tag: string; found: ReadonlySet<string> | null }>) {
  const navigate = useNavigate();
  const query = useNoteGraph();
  return (
    <Loaded query={query}>
      {(graph) => (
        <section aria-label={t("net.label")} className="flex flex-col gap-2">
          <Net
            label={t("net.label")}
            dots={ofNotes(graph).dots.map(({ id, title, links, missing, tags }) => ({
              id,
              title,
              size: Math.min(10 + 3 * Math.sqrt(links), 30),
              weight: links,
              hollow: missing,
              // The list holds 200 at most; the tag itself stands at every dot.
              lit: !found || found.has(id) || (!!tag && !!tags?.includes(tag)),
            }))}
            lines={ofNotes(graph).lines}
            onOpen={(id) => navigate(noteAt(id))}
          />
          <p className="text-xs text-muted-foreground">
            {[
              t("net.how"),
              graph.left_out > 0 && t(graph.left_out === 1 ? "net.leftOut1" : "net.leftOut", { count: graph.left_out }),
            ]
              .filter(Boolean)
              .join(" ")}
          </p>
        </section>
      )}
    </Loaded>
  );
}
