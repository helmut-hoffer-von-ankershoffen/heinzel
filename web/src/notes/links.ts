// Links between notes. In a note they lead from file to file, so that every editor follows them; here to the note's page.
import type { NoteLink } from "./queries";

export const noteAt = (id: string) => `/heinzel/note/${id}`;

const decoded = (way: string) => {
  try {
    return decodeURIComponent(way);
  } catch {
    return way;
  }
};
const plain = (words: string) => words.replace(/[[\]\\]/g, "\\$&");

/** `text` with each link to a note leading to its page; one that isn't written yet, or is in the trash, is only its words. */
export function linked(text: string, links: NoteLink[]): string {
  const known = new Map(links.map((one) => [one.title.toLocaleLowerCase(), one]));
  const to = (title: string, words: string) => {
    const one = known.get(title.toLocaleLowerCase());
    return one?.note && !one.deleted ? `[${plain(words)}](${noteAt(one.note)})` : plain(words);
  };
  return text
    .replace(/\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g, (_, title: string, words?: string) =>
      to(title.trim(), words ?? title),
    )
    .replace(/(?<!!)\[([^\]]*)\]\((?!\w+:|\/)([^()\s]+)\.md\)/g, (_, words: string, way: string) =>
      to(decoded(way.split("/").at(-1) ?? way), words),
    );
}
