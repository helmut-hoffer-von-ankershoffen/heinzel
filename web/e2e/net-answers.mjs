// Made-up talk between Heinzels, as the module counts it (ADR 0242): nobody, a few, or a whole crew on two Macs.
const ago = (minutes) => new Date(Date.now() - minutes * 60_000).toISOString();
const ID = "hz-01ARZ3NDEKTSV4RRFFQ69G5F";
const HATS = ["red", "teal", "ochre", "green", "blue", "purple", "rust", "slate"];
const NAMES = ["Helmi", "Nele", "Bruno", "Ida", "Emil", "Nora", "Pip", "Lotte", "Oskar", "Frieda", "Anton", "Mathilda"];
const ENDS = ["AV", "AW", "AX", "AY", "B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8"];
const here = (index) => ({ heinzel: `${ID}${ENDS[index]}`, name: NAMES[index], workspace: "", workspace_name: "" });
const ada = { heinzel: `${ID}AZ`, name: "Ada", workspace: "ws-1", workspace_name: "birch" };

export function netAnswers(state) {
  const count = { nothing: 1, one: 4, many: 12 }[state];
  const line = (one, other, messages, minutes) => ({
    one,
    other,
    topic: "",
    messages,
    last: ago(minutes),
    follows: false,
  });
  const into = (one, topic, messages, follows) => ({
    one,
    other: null,
    topic,
    messages,
    last: messages ? ago(200) : null,
    follows,
  });
  const lines =
    state === "nothing"
      ? []
      : [
          line(here(0), here(1), 24, 12),
          line(here(2), here(0), 3, 300),
          line(here(0), ada, 6, 60 * 30),
          into(here(0), "choir", 0, true),
          into(here(1), "choir", 9, true),
          into(here(0), "garden", 2, false),
          into(ada, "choir", 1, false),
          line(here(1), here(3), 2, 60 * 50),
          ...(state === "many"
            ? [
                ...Array.from({ length: 8 }, (_, index) =>
                  line(here(index + 4), here(index % 4), 2 ** (index % 6), 90 * index + 5),
                ),
                ...Array.from({ length: 6 }, (_, index) =>
                  into(
                    here(index + 4),
                    ["garden", "weather", "a-very-long-topic-about-the-summer"][index % 3],
                    index,
                    true,
                  ),
                ),
                line(here(0), here(8), 1, 60 * 70),
              ]
            : []),
        ];
  const heinzels = [
    ...Array.from({ length: count }, (_, index) => ({
      ...here(index),
      gone: index === 3,
      look: {
        age: "grown",
        build: "regular",
        beard: index % 2 ? "none" : "medium",
        hat: HATS[index % 8],
        shirt: null,
        accessories: [],
      },
    })),
    ...(state === "nothing" ? [] : [{ ...ada, gone: false, look: null }]),
  ];
  const said = (by, to, text, minutes) => ({
    message_id: `msg-c${minutes}`,
    kind: "message",
    by,
    to: [to],
    text,
    at: ago(minutes),
    answers: null,
    waits: false,
    chain: { chain_id: "msg-c", step: 1, own_word: true, outside: false },
    mark: null,
    written_in: "",
    turn: null,
    reached: [],
    topics: [],
  });
  const last = (by, text) => ({ by, at: ago(200), text, message_id: "msg-l" });
  let follows =
    state === "nothing"
      ? []
      : [
          {
            topic: "choir",
            since: ago(60 * 24 * 9),
            at_once: false,
            last: last(here(1), "The choir practises on Tuesday at eight, in the old school."),
          },
        ];
  const writes =
    state === "nothing"
      ? []
      : [
          {
            topic: "garden",
            times: 2,
            last: last(here(0), "The roses need water."),
            followers: [{ ...here(2), at_once: true }],
          },
        ];
  return {
    "/api/heinzel/crew-net": (_, query) => {
      const session = query.get("session_id");
      const mine = ({ one, other }) =>
        !session || [one, other].some((end) => end && !end.workspace && end.heinzel === session);
      const shown = lines.filter(mine);
      return {
        heinzels,
        topics: [...new Set(lines.map(({ topic }) => topic).filter(Boolean))].map((topic) => ({ topic, messages: 10 })),
        lines: shown,
        left_out: 0,
        missing: state === "many" ? ["birch has not been heard since Thursday."] : [],
      };
    },
    "/api/heinzel/crew-talk": () => ({
      messages: [
        said(here(0), here(1), "Can you sing on Tuesday?", 14),
        said(here(1), here(0), "Yes, I bring Bruno along.", 12),
      ],
      more: false,
      zone: "Europe/Berlin",
    }),
    "/api/heinzel/topics-of": () => ({ follows, writes }),
    /** Follows or stops: the same press as on the page of a topic. */
    "/api/heinzel/topic-follow": ({ topic, stop }) => {
      const others = follows.filter((one) => one.topic !== topic);
      follows = stop ? others : [...others, { topic, since: ago(0), at_once: false, last: null }];
      return { topics: [] };
    },
  };
}
