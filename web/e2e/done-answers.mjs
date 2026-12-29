// What hz answers to the tab "Done" of "Inside NAME" (chat-inside.mjs): a list of the household that was changed twice
// and then deleted, more files than stand beside the chat, a sub-Heinzel and a command that ended, and calls of tools.

/** `session`: whose; `at`: the moment so many minutes ago. `state.able`: whether hz keeps files here at all. */
export function doneAnswers(session, at, { empty = false } = {}) {
  const state = { able: true, restored: [] };
  const why = { turn: "t3", by: "person", asked: "Write the list for the plum cake.", job: "", at: at(50) };
  const by = { session_id: session, heinzel: "Helmi", helper: "", command: "", name: "" };
  const file = (number, what, path, minutes, more = {}) => ({
    ...{ id: `0-${number}`, at: at(minutes), what, path, where: "Files", size: 40, number, folder: "", who: [by], why },
    ...{ can_restore: what !== "made", restored: state.restored.includes(number), outside: false },
    ...more,
  });
  const cake = () => [
    file(9, "removed", "plum cake.md", 12),
    file(8, "changed", "plum cake.md", 30),
    file(7, "made", "plum cake.md", 48),
  ];
  const others = ["garden.md", "choir.md", "week.md", "trip.md", "birthdays.md", "books.md"];
  const files = () => [
    { ...cake()[0], earlier: { made: 1, changed: 1, removed: 0, later: false } },
    ...others.map((path, index) => file(6 - index, "made", path, 60 + index)),
  ];
  const opened = {
    "0-9": { text: "Plums, 1 kg\nYeast\n", lines: [] },
    "0-8": {
      text: "Plums, 1 kg\nYeast\n",
      lines: [
        { sign: " ", text: "Plums, 1 kg" },
        { sign: "-", text: "Baking powder" },
        { sign: "+", text: "Yeast" },
      ],
    },
  };
  const call = (id, more = {}) => ({
    ...{ id, at: at(40), seconds: 1.4, tool: "search", title: "Search the web", about: "plums in season" },
    ...{ status: "completed", commands: [], commands_failed: 0, helper: "", calls: [] },
    ...more,
  });
  const work = (more) => ({
    ...{ id: "h-ovens", kind: "helper", name: "Compares three ovens", state: "done", words: "Done." },
    ...{ started: at(45), ended: at(43), seconds: 95, background: true, why, billing: "api", cost_usd: 0.02 },
    ...{ model: "Haiku 5.5", effort: "low" },
    ...more,
  });
  const command = { id: "c-1", kind: "command", name: "Sorts the list", state: "failed", words: "Exit code 2." };
  const plain = { model: "", effort: "", billing: "", cost_usd: null };
  const answers = {
    "/api/heinzel/done-files": (_, query) => {
      if (!state.able) return { able: false, files: [], before: "" };
      const open = query.get("open");
      if (open) {
        const kept = { kind: "text", picture: "", whole: true, hidden: false, kept_before: true, kept_after: true };
        return { able: true, before: "", opened: { id: open, ...kept, ...opened[open] } };
      }
      if (query.get("file")) return { able: true, files: cake(), before: "" };
      const words = query.get("words") ?? "";
      return { able: true, files: empty ? [] : files().filter(({ path }) => path.includes(words)), before: "" };
    },
    "/api/heinzel/space-restore": ({ number }) => {
      state.restored.push(number);
      return { folder: "Files", changes: [] };
    },
    "/api/heinzel/done-work": (_, query) =>
      query.get("open")
        ? {
            ...{ works: [], running: [], before: "" },
            opened: {
              ...{ id: "h-ovens", line: "Compare three ovens under 700 euros.", folder: "", first: 1, whole: true },
              ...{ text: "The second one is the quietest.", outside: true, hidden: false, files: [] },
              steps: [call(21, { about: "quiet ovens" })],
            },
          }
        : { works: empty ? [] : [work({}), work({ ...command, ...plain })], running: [], before: "" },
    "/api/heinzel/done-calls": (_, query) =>
      query.get("open")
        ? {
            ...{ answers: [], tools: [], before: "", looked_to: null },
            opened: {
              ...{ id: Number(query.get("open")), copy_kept: "yes", came_back: "Plums are in season until October." },
              ...{ went_in: [{ name: "words", value: "plums in season" }], whole: true, hidden: true },
            },
          }
        : {
            answers: empty ? [] : [{ why, calls: [call(11), call(12, { status: "failed", about: "yeast" })] }],
            tools: empty ? [] : [{ tool: "search", title: "Search the web", calls: 2 }],
            ...{ before: "", looked_to: null },
          },
  };
  return { answers, state };
}
