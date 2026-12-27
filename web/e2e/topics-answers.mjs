// Made-up topics, as the module answers them (ADR 0231): none, a few, or a long talk.
const ago = (minutes) => new Date(Date.now() - minutes * 60_000).toISOString();
const NELE = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
const BRUNO = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAX";
const NAMES = {
  [NELE]: "Nele",
  [BRUNO]: "Bruno",
  "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV": "Helmi",
  "hz-01ARZ3NDEKTSV4RRFFQ69G5FAY": "Ida",
};
const here = (heinzel) => ({ heinzel, name: NAMES[heinzel] ?? "Heinzel", workspace: "", workspace_name: "" });
const ada = { heinzel: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAZ", name: "Ada", workspace: "ws-1", workspace_name: "birch" };

export function topicsAnswers(state) {
  let count = 0;
  const said = (by, text, minutes) => {
    count += 1;
    return {
      message_id: `msg-t${String(count).padStart(4, "0")}`,
      kind: "message",
      by,
      to: [here(BRUNO)],
      text,
      at: ago(minutes),
      answers: null,
      waits: false,
      chain: { chain_id: "msg-t", step: 1, own_word: true, outside: false },
      mark: null,
      written_in: "",
      turn: null,
      reached: [],
      topics: ["choir"],
    };
  };
  const long = Array.from({ length: 120 }, (_, index) =>
    said(here(NELE), `Practice number ${index + 1} went well.`, 60 * 24 * (130 - index)),
  );
  const now = {
    talk: [
      ...(state === "many" ? long : []),
      said(here(NELE), "The choir practises on Tuesday at eight, in the old school.", 300),
      said(ada, "I bring the tea.", 120),
      said(null, "On Tuesday I come later, at half past eight.", 30),
    ],
    topics:
      state === "nothing"
        ? []
        : [
            {
              topic: "choir",
              followers: [
                { ...here(BRUNO), at_once: false },
                { ...ada, at_once: null },
              ],
              you_follow: false,
              messages: 3,
              last: ago(30),
              notes: 1,
            },
            { topic: "garden", followers: [], you_follow: true, messages: 1, last: ago(60 * 24 * 20), notes: 0 },
            { topic: "weather", followers: [], you_follow: false, messages: 2, last: ago(60 * 24 * 30), notes: 0 },
          ],
    /** The answer to the next press is lost, though the message is written. */
    lose: false,
    requests: new Set(),
  };
  const answers = {
    "/api/heinzel/topics": () => ({ topics: now.topics }),
    "/api/heinzel/topic": (_, query) => {
      const words = query.get("words")?.toLowerCase();
      const found = now.talk.filter(({ text }) => !words || text.toLowerCase().includes(words));
      const limit = Number(query.get("limit"));
      return {
        messages: query.get("topic") === "choir" ? found.slice(-limit) : [],
        more: found.length > limit,
        zone: "Europe/Berlin",
      };
    },
    "/api/heinzel/topic-write": ({ text, request_id: id }) => {
      if (!now.requests.has(id)) now.talk = [...now.talk, said(null, text, 0)];
      now.requests.add(id);
      if (now.lose) {
        now.lose = false;
        return { status: 500, error: "The answer was lost." };
      }
      return now.talk.at(-1);
    },
    "/api/heinzel/topic-follow": ({ topic, session_id: who, stop, at_once: atOnce }) => {
      now.topics = now.topics.map((one) => {
        if (one.topic !== topic) return one;
        if (!who) return { ...one, you_follow: !stop };
        const others = one.followers.filter(({ heinzel }) => heinzel !== who);
        return { ...one, followers: stop ? others : [{ ...here(who), at_once: atOnce ?? false }, ...others] };
      });
      return { topics: now.topics };
    },
  };
  return { now, answers };
}
