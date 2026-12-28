// Made-up notes and shared files, as the module answers them (ADR 0218, 0224): none, a few, or 300 of them.
const ago = (minutes) => new Date(Date.now() - minutes * 60_000).toISOString();
const by = (name, heinzel = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW") => ({ name, heinzel: name ? heinzel : null, turn: "" });
let number = 0;
const idOf = (count) => `n-${String(count).padStart(10, "0")}`;
const note = (title, text, tags, who, minutes, more = {}) => {
  number += 1;
  return {
    text,
    versions: [{ by: by(who), at: ago(minutes) }],
    row: {
      note: idOf(number),
      kind: "Note",
      title,
      workspace: "larch",
      mine: true,
      file: `larch/${title}.md`,
      begins: text
        .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
        .replace(/[#*]/g, "")
        .split("\n")[0],
      tags,
      by: by(who),
      at: ago(minutes),
      links: 0,
      mark: { private: [], strangers: false },
      heinzel: null,
      away: null,
      ...more,
    },
  };
};
/** What the head of a note says about how far it holds; most say nothing. */
const plain = {
  status: "stable",
  fresh: "",
  stale_after: "",
  instead: null,
  tier: "unverified",
  checks: [],
  sources: [],
};
const HALL = {
  title: "Where the choir sings",
  text: "In the old hall until summer[^plan], then in the school.\n\n[^plan]: The plan of the town.",
  standing: () => ({
    fresh: "stale",
    stale_after: "2026-11-01",
    checks: [{ by: "human:owner", person: true, at: ago(60 * 24 * 40), current: false }],
    sources: [
      {
        resource: "https://example.org/plan",
        id: "plan",
        title: "The plan of the town",
        author: "Town hall",
        last_modified: "2026-05-02",
      },
      { resource: "What Nele said on the phone", id: "", title: "", author: "", last_modified: "" },
    ],
  }),
};
const some = () => {
  number = 0;
  return [
    note(
      "Choir",
      "Our choir practises on **Tuesdays at eight**, in the old school.\n\n- [Nele](Nele.md) sings alto\n- bring [tea](Tea.md)",
      ["choir", "week"],
      "Nele",
      4,
    ),
    note("Nele", "My sister. Her birthday is in May.\n\nSings in the [choir](Choir.md).", ["family"], "", 90),
    note("Plants on the balcony", "Water them every other day in summer.", ["home", "plants"], "Bruno", 60 * 30),
    note("Letter from the landlord", "They will check the heating in March.", ["home"], "Helmi", 60 * 50, {
      mark: { private: ["mail"], strangers: true },
    }),
    note("Boat", "The boat is at the lake until October.", ["summer"], "Ada", 60 * 24 * 12, {
      mine: false,
      workspace: "birch",
    }),
  ];
};
const lots = () => [
  ...some(),
  ...Array.from({ length: 295 }, (_, index) =>
    note(
      `Day ${index + 1}`,
      `What was good on day ${index + 1}. See ${index % 9 === 0 ? "the [choir](Choir.md)" : `[another day](Day%20${Math.floor(index / 9) * 9 + 1}.md)`}.`,
      [`tag-${index % 20}`],
      ["Nele", "", "Helmi"][index % 3],
      60 * 24 * (13 + index),
    ),
  ),
];

/** Two more notes: one says until when it holds and what it is made from, and it took the place of the other. */
export const withHall = (kept) => {
  const hall = { ...note(HALL.title, HALL.text, ["choir"], "Nele", 60 * 24 * 20), standing: HALL.standing() };
  const old = note("Where the choir sang", "In the church.", ["choir"], "Nele", 60 * 24 * 90);
  const instead = { note: hall.row.note, title: HALL.title, workspace: hall.row.workspace, around: "", mark: null };
  old.standing = { status: "deprecated", instead };
  kept.notes = [...kept.notes, hall, old];
};

export function notesAnswers(state) {
  const now = {
    notes: { nothing: () => [], few: some, many: lots }[state](),
    joins:
      state === "few"
        ? [
            {
              join: "join-1",
              old: "singing",
              new: "choir",
              at: ago(10),
              by: by("Helmi"),
              notes: [],
              both: [],
              followers: [],
              undone: false,
            },
          ]
        : [],
    changes:
      state === "nothing"
        ? []
        : [
            {
              number: 3,
              at: ago(6),
              what: "changed",
              path: "Balcony/plan.md",
              size: 812,
              who: [{ session_id: "hz-1", heinzel: "Bruno", command: "Plan" }],
              can_restore: true,
              outside: false,
            },
            {
              number: 2,
              at: ago(60 * 26),
              what: "removed",
              path: "Pictures/a-very-long-name-of-a-picture-of-the-whole-balcony-in-summer.jpg",
              size: null,
              who: [
                { session_id: "hz-1", heinzel: "Bruno", command: "Smaller" },
                { session_id: "hz-2", heinzel: "Nele", command: "Look" },
              ],
              can_restore: true,
              outside: false,
            },
            {
              number: 1,
              at: ago(60 * 24 * 9),
              what: "made",
              path: "Balcony/plan.md",
              size: 400,
              who: [],
              can_restore: false,
              outside: false,
            },
          ],
    /** Somebody else saves in between. */
    conflict: false,
  };
  const find = (id) => now.notes.find(({ row }) => row.note === id);
  const linksIn = ({ text }) =>
    [...text.matchAll(/\[([^\]]*)\]\(([^)]*)\.md\)/g)].map(([, , way]) => decodeURIComponent(way));
  const link = (title, around) => {
    const other = now.notes.find(({ row }) => row.title === title);
    return { title, note: other?.row.note ?? null, deleted: other?.row.away ?? null, workspace: "larch", around };
  };
  const full = (one) => ({
    row: { ...one.row, links: linksIn(one).length },
    version: `v${one.versions.length}`,
    text: one.text,
    head: {},
    standing: { ...plain, ...one.standing },
    links_to: linksIn(one).map((title) => link(title, "")),
    linked_from: now.notes
      .filter((other) => !other.row.away && linksIn(other).includes(one.row.title))
      .slice(0, 5)
      .map((other) => link(other.row.title, other.row.begins)),
    versions: one.versions.map((each, index) => ({
      number: one.versions.length - index,
      title: one.row.title,
      undoes: null,
      mark: one.row.mark,
      ...each,
    })),
    sections: [],
    can_undo: true,
    shown: null,
  });
  const list = (query) => {
    const [words, tag, away] = [query?.get("words")?.toLowerCase(), query?.get("tag"), query?.get("away") === "true"];
    const standing = now.notes.filter(({ row }) => !row.away);
    const found = (away ? now.notes.filter(({ row }) => row.away) : standing).filter(
      ({ row, text }) =>
        (!tag || row.tags.includes(tag)) && (!words || `${row.title} ${text}`.toLowerCase().includes(words)),
    );
    const tags = new Map();
    for (const { row } of standing) for (const each of row.tags) tags.set(each, (tags.get(each) ?? 0) + 1);
    return {
      folder: "/home/ada/Heinzel/Notes",
      workspace: "larch",
      kept: standing.length,
      found: found.length,
      notes: found.slice(0, Number(query?.get("limit") ?? 50)).map((one) => full(one).row),
      tags: [...tags].map(([each, notes]) => ({ tag: each, notes, by: [] })).sort((a, b) => b.notes - a.notes),
      workspaces: [],
      unread: [],
      called_as_lists: standing.length ? ["larch/Trips/index.md"] : [],
      joins: now.joins,
    };
  };
  const one = (id) => (find(id) ? full(find(id)) : { status: 404, error: "There is no such note." });
  const change = (id, more) => {
    Object.assign(find(id).row, more);
    return one(id);
  };
  const graph = () => {
    const standing = now.notes.filter(({ row }) => !row.away);
    const ids = new Map(standing.map(({ row }) => [row.title, row.note]));
    const edges = standing.flatMap((one) =>
      [...new Set(linksIn(one))].map((title) => ({
        source: one.row.note,
        target: ids.get(title) ?? `missing:${title}`,
      })),
    );
    const ends = (id) => edges.filter(({ source, target }) => source === id || target === id).length;
    const missing = [...new Set(edges.map(({ target }) => target))].filter((id) => id.startsWith("missing:"));
    return {
      kept: standing.length,
      left_out: state === "many" ? 12 : 0,
      edges,
      nodes: [
        // A Heinzel's own page: hz counts it, the page leaves it out.
        {
          id: "n-page",
          title: "Nele 2",
          kind: "Heinzel",
          missing: false,
          tags: [],
          workspace: "larch",
          links: 0,
          steps: null,
        },
        ...standing.map(({ row }) => ({
          id: row.note,
          title: row.title,
          kind: "Note",
          missing: false,
          tags: row.tags,
          workspace: row.workspace,
          links: ends(row.note),
          steps: null,
        })),
        ...missing.map((id) => ({
          id,
          title: id.slice(8),
          kind: "Note",
          missing: true,
          tags: [],
          workspace: "",
          links: ends(id),
          steps: null,
        })),
      ],
    };
  };
  const answers = {
    "/api/heinzel/note-graph": graph,
    "/api/heinzel/notes": async (_, query) => {
      // The trash comes late: until then nothing else may stand in its place.
      if (query.get("away") === "true") await new Promise((done) => setTimeout(done, 600));
      return list(query);
    },
    "/api/heinzel/note": (_, query) => one(query.get("note")),
    "/api/heinzel/note-save": ({ note: id, title, tags, text, checked }) => {
      if (now.conflict) return { status: 400, error: "Nele has changed this note meanwhile. Open it again." };
      if (!id) {
        const made = note(title, text, tags, "", 0);
        now.notes = [made, ...now.notes];
        return full(made);
      }
      const old = find(id);
      if (checked) {
        old.row.mark = { private: old.row.mark.private, strangers: false };
        const checks = [{ by: "human:owner", person: true, at: ago(0), current: true }];
        old.standing = { ...old.standing, tier: "human-reviewed", checks };
      } else {
        old.text = text;
        Object.assign(old.row, { title, tags, by: by(""), at: ago(0) });
        old.versions = [{ by: by(""), at: ago(0) }, ...old.versions];
      }
      return one(id);
    },
    "/api/heinzel/note-delete": ({ note: id }) => change(id, { away: ago(0) }),
    "/api/heinzel/note-bring-back": ({ note: id }) => change(id, { away: null }),
    "/api/heinzel/note-undo": ({ note: id }) => {
      find(id).versions.shift();
      return one(id);
    },
    "/api/heinzel/note-drop": ({ note: id }) => {
      now.notes = now.notes.filter(({ row }) => row.note !== id);
      return list();
    },
    "/api/heinzel/note-tag-undo": () => {
      const [join] = now.joins;
      now.joins = [];
      return { ...join, undone: true };
    },
    "/api/heinzel/space-changes": () => ({ folder: "/home/ada/Heinzel/Files", changes: now.changes }),
    "/api/heinzel/space-restore": ({ number: which }) => {
      const old = now.changes.find((each) => each.number === which);
      now.changes = [{ ...old, number: 9, at: ago(0), what: "changed", who: [], can_restore: true }, ...now.changes];
      return { folder: "/home/ada/Heinzel/Files", changes: now.changes };
    },
  };
  return { now, answers };
}
